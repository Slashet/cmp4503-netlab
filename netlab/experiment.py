import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from .agent import link_label
from .faults import AUDIT_PATH, autofix_enabled
from .foundry import Foundry
from .live import request_admin, request_measure
from .monitor import STATUS_PATH


RECORDS = AUDIT_PATH.with_name("experiments.jsonl")
FAULTS = {"healthy": "none", "down": "link_failure", "loss": "packet_loss", "delay": "high_delay"}


def append_record(record):
    RECORDS.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(RECORDS, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def ping(source, destination):
    result = request_measure({"action": "ping", "source": source,
                              "destination": destination, "count": 5})
    return {**result, "observed_at": time.time()}


def udp_measurement(source, destination):
    flow = request_admin({"action": "traffic.start", "source": source, "destination": destination,
                          "size": 128, "rate": 100, "count": 150, "duration": None})
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        for candidate in request_admin({"action": "traffic.list"}):
            if candidate["id"] == flow["id"] and candidate["status"] == "finished":
                return candidate
        time.sleep(0.25)
    request_admin({"action": "traffic.stop", "id": flow["id"]})
    raise ValueError("UDP ölçümü zamanında tamamlanmadı.")


def read_detection(source, destination, started_at):
    try:
        status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    events = status["closed_events"] + [pair["event"] for pair in status["pairs"] if "event" in pair]
    return next((event["opened_at"] for event in events
                 if {event["source"], event["destination"]} == {source, destination}
                 and event["opened_at"] >= started_at), None)


def agent_run(source, destination):
    env = {name: value for name, value in os.environ.items() if name.startswith("NETLAB_FOUNDRY_")}
    result = subprocess.run(
        ["/usr/sbin/runuser", "-u", "nobody", "--", sys.executable, "-B", "-m", "netlab",
         "diagnose", source, destination],
        cwd=Path(__file__).resolve().parent.parent, env=env, text=True, encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=55, check=True,
    )
    return json.loads(result.stdout)


def topology_revision(snapshot):
    return hashlib.sha256(json.dumps({"topology": snapshot["topology"],
                                      "addresses": snapshot["addresses"]},
                                     sort_keys=True).encode("utf-8")).hexdigest()


def run_experiment(args):
    import fcntl

    if autofix_enabled():
        raise ValueError("Otomatik çözüm açıkken deney koşulamaz; arızaları monitör geri alır. "
                         "Önce: sudo netlab ai auto off")
    if not 1 <= args.repeats <= 10:
        raise ValueError("Tekrar sayısı 1–10 arasında olmalı.")
    if args.kind != "healthy" and args.link is None:
        raise ValueError("Arızalı koşu için iki link arayüzü gerekli.")
    if args.kind == "healthy" and (args.link or args.value is not None or args.direction):
        raise ValueError("Sağlıklı koşu arıza parametresi almaz.")
    if args.kind == "down" and (args.value is not None or args.direction not in (None, "both")):
        raise ValueError("Link kopması iki yönlüdür ve değer almaz.")
    if not args.measure_only:
        Foundry()

    RECORDS.parent.mkdir(mode=0o700, exist_ok=True)
    with RECORDS.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Başka bir deney grubu çalışıyor.") from error
        return [run_trial(args) for _ in range(args.repeats)]


def run_trial(args):
    if request_admin({"action": "fault.show"}):
        raise ValueError("Deneyden önce etkin arızaları geri al.")
    source, destination = args.source, args.destination
    snapshot = request_measure({"action": "inspect"})
    revision = topology_revision(snapshot)
    pair = args.link or []
    location = " <-> ".join(sorted(pair))
    if pair and location not in {link_label(link) for link in snapshot["topology"]["links"]}:
        raise ValueError("Verilen arayüzler tek bir lab linkine ait olmalı.")
    direction = args.direction or ("left" if args.kind in ("loss", "delay") else "both")
    value = args.value if args.value is not None else {"loss": 25, "delay": 50}.get(args.kind)
    record = {
        "id": uuid4().hex, "lab_id": snapshot["lab_id"], "topology_revision": revision,
        "source": source, "destination": destination, "started_at": time.time(),
        "ground_truth": {"fault_type": FAULTS[args.kind], "interfaces": pair, "location": location,
                         "direction": direction if pair else None, "value": value},
        "measure_only": args.measure_only, "agent": None, "error": None, "recovery": None,
    }
    applied = False
    try:
        ping(source, destination)
        record["baseline"] = ping(source, destination)
        if record["baseline"]["received"] != 5:
            raise ValueError("Deney başlangıcında yol sağlıklı değil.")
        if pair:
            effect = request_admin({"action": "fault.apply", "left": pair[0], "right": pair[1],
                                    "kind": args.kind, "value": value, "direction": direction,
                                    "duration": 120})
            applied = True
            record["ground_truth"]["injection"] = effect
        record["condition_at"] = effect["applied_at"] if applied else time.time()
        record["ping"] = ping(source, destination)
        record["udp"] = udp_measurement(source, destination)
        if not args.measure_only:
            record["diagnosis_started_at"] = time.time()
            record["agent"] = agent_run(source, destination)
            record["diagnosis_finished_at"] = time.time()
        record["detected_at"] = read_detection(source, destination, record["condition_at"])
    except (ValueError, OSError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        # Do not serialize subprocess environments or credentials.
        record["error"] = type(error).__name__ if not isinstance(error, ValueError) else str(error)
        if isinstance(error, KeyboardInterrupt):
            raise
    finally:
        if applied:
            try:
                request_admin({"action": "fault.clear", "left": pair[0], "right": pair[1]})
            except (ValueError, OSError) as error:
                record["restore_error"] = str(error)
        try:
            record["recovery"] = ping(source, destination)
            after = request_measure({"action": "inspect"})
            if after["lab_id"] != snapshot["lab_id"] or topology_revision(after) != revision:
                record["error"] = "Deney sırasında lab topolojisi değişti."
        except (ValueError, OSError) as error:
            record["recovery_error"] = str(error)
        record["finished_at"] = time.time()
        append_record(record)
    return record


def experiment_report():
    records = [json.loads(line) for line in RECORDS.read_text(encoding="utf-8").splitlines()]
    faults = healthy = false_alarms = monitor_alarms = types = locations = correct = model_runs = 0
    inconclusive = 0
    durations, detection, diagnosis = [], [], []
    for record in records:
        if record.get("measure_only"):
            continue
        model_runs += 1
        truth = record["ground_truth"]
        result = (record["agent"] or {}).get("diagnosis", {})
        status = result.get("status")
        inconclusive += status not in ("healthy", "fault_found")
        if truth["fault_type"] == "none":
            healthy += 1
            false_alarms += status == "fault_found"
            monitor_alarms += record.get("detected_at") is not None
        else:
            faults += 1
            type_ok = status == "fault_found" and result.get("fault_type") == truth["fault_type"]
            sites = set(result.get("suspected_location", []))
            location_ok = status == "fault_found" and (
                sites == {truth["location"]} or sites == set(truth["interfaces"])
            )
            types += type_ok
            locations += location_ok
            correct += type_ok and location_ok
        if "diagnosis_finished_at" in record:
            durations.append(record["diagnosis_finished_at"] - record["diagnosis_started_at"])
            diagnosis.append(record["diagnosis_finished_at"] - record["condition_at"])
        if record.get("detected_at") is not None:
            detection.append(record["detected_at"] - record["condition_at"])
    return {
        "records": len(records), "model_runs": model_runs,
        "fault_trials": faults, "healthy_trials": healthy,
        "inconclusive_or_failed": inconclusive,
        "type_accuracy": types / faults if faults else None,
        "location_accuracy": locations / faults if faults else None,
        "diagnosis_accuracy": correct / faults if faults else None,
        "false_alarm_rate": false_alarms / healthy if healthy else None,
        "monitor_false_alarm_rate": monitor_alarms / healthy if healthy else None,
        "diagnosis_seconds": durations,
        "condition_to_detection_seconds": detection,
        "condition_to_diagnosis_seconds": diagnosis,
    }
