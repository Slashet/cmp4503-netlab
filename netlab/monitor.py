import json
import os
import shutil
import signal
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations, islice
from pathlib import Path
from threading import Event
from uuid import uuid4

from .agent import diagnose_with_foundry
from .ai_view import HISTORY, save_result
from .faults import autofix_enabled
from .foundry import Foundry
from .live import request_measure
from .remedy import apply_remedy


STATUS_PATH = Path("/run/cmp4503-monitor/status.json")


def setting(name, default, lower, upper):
    value = float(os.environ.get(f"NETLAB_{name}", default))
    if not lower <= value <= upper:
        raise ValueError(f"NETLAB_{name} değeri {lower}–{upper} arasında olmalı.")
    return value


class Monitor:
    def __init__(self):
        self.interval = setting("INTERVAL", 0.75, 0.2, 60)
        self.probes = int(setting("PING_COUNT", 3, 1, 10))
        self.loss = setting("LOSS_THRESHOLD", 20, 1, 100)
        self.delay = setting("DELAY_THRESHOLD_MS", 20, 1, 1000)
        self.repeats = int(setting("CONFIRM_WINDOWS", 2, 1, 10))
        self.lab_id = None
        self.index = 0
        self.pairs = {}
        self.history = deque(maxlen=32)

    def close_event(self, state, reason):
        event = state.pop("event", None)
        if event:
            self.history.append({**event, "closed_at": time.time(), "close_reason": reason})

    def discovery(self, snapshot):
        if snapshot["lab_id"] != self.lab_id:
            for state in self.pairs.values():
                self.close_event(state, "lab_changed")
            self.pairs.clear()
            self.lab_id = snapshot["lab_id"]
            self.index = 0
        hosts = sorted(snapshot["addresses"])
        pairs = list(islice(combinations(hosts, 2), 128))
        for pair in self.pairs.keys() - set(pairs):
            self.close_event(self.pairs.pop(pair), "topology_changed")
        return pairs

    def record(self, pair, ping):
        state = self.pairs.setdefault(pair, {"consecutive": 0, "recovery": 0})
        now = time.time()
        baseline = state.get("baseline_ms")
        rtt = ping["average_rtt_ms"]
        delayed = rtt is not None and rtt >= max(self.delay, (baseline or 0) * 3)
        loss = ping["loss_percent"] >= self.loss
        symptom = "loss_and_delay" if loss and delayed else (
            "loss" if loss else ("delay" if delayed else None)
        )
        state["last_measurement"] = {**ping, "id": uuid4().hex, "observed_at": now}
        if symptom:
            state["recovery"] = 0
            state["consecutive"] += 1
            if state["consecutive"] >= self.repeats and "event" not in state:
                state["event"] = {
                    "id": uuid4().hex, "source": pair[0], "destination": pair[1],
                    "opened_at": now, "symptom": symptom, "trigger": state["last_measurement"],
                }
                print(f"Olay açıldı {state['event']['id']} {pair[0]} {pair[1]} {symptom}", flush=True)
        else:
            state["consecutive"] = 0
            state["recovery"] += 1
            if state["recovery"] >= self.repeats:
                self.close_event(state, "recovered")
            if rtt is not None and ping["loss_percent"] == 0:
                state["baseline_ms"] = rtt if baseline is None else 0.8 * baseline + 0.2 * rtt

    def sample(self):
        try:
            snapshot = request_measure({"action": "inspect"})
        except (FileNotFoundError, ConnectionRefusedError):
            return self.status("lab_waiting")
        except (ValueError, OSError) as error:
            return self.status("measure_error", error=str(error))

        pairs = self.discovery(snapshot)
        if pairs:
            pair = pairs[self.index % len(pairs)]
            try:
                ping = request_measure({"action": "ping", "source": pair[0], "destination": pair[1],
                                        "count": self.probes})
            except (FileNotFoundError, ConnectionRefusedError):
                return self.status("lab_waiting")
            except (ValueError, OSError) as error:
                self.index += 1
                return self.status("measure_error", snapshot, str(error))
            self.record(pair, ping)
            state = self.pairs[pair]
            if state["consecutive"] != 1 or self.repeats == 1:
                self.index += 1
        return self.status("watching", snapshot)

    def status(self, state, snapshot=None, error=None):
        return {
            "state": state, "observed_at": time.time(), "lab_id": self.lab_id,
            "error": error, "observation": snapshot,
            "pairs": [{"source": pair[0], "destination": pair[1], **value}
                      for pair, value in self.pairs.items()],
            "closed_events": list(self.history),
        }


def history_paths():
    public = STATUS_PATH.with_name(HISTORY)
    if not os.environ.get("STATE_DIRECTORY"):
        return [public]
    # DynamicUser keeps the state directory private, so users read a copy next to the status file.
    durable = Path(os.environ["STATE_DIRECTORY"]) / HISTORY
    if durable.exists():
        shutil.copyfile(durable, public)
    return [public, durable]


def diagnose_and_fix(source, destination, trigger):
    result = diagnose_with_foundry(source, destination, trigger)
    if autofix_enabled():
        result["remedy"] = apply_remedy(source, destination, result)
        print(f"Otomatik çözüm {source} {destination}: {json.dumps(result['remedy'])}", flush=True)
    return result


def main():
    stop = Event()

    def finish(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)
    monitor = Monitor()
    temporary = STATUS_PATH.with_suffix(".tmp")
    history = history_paths()
    try:
        Foundry()
        configured = True
    except ValueError:
        configured = False

    task = event = None
    next_diagnosis = 0
    with ThreadPoolExecutor(max_workers=1) as worker:
        while not stop.is_set():
            status = monitor.sample()
            if task is not None and task.done():
                try:
                    event["diagnosis"] = task.result()
                except ValueError as error:
                    event["diagnosis"] = {"error": str(error)}
                event["diagnosed_at"] = time.time()
                save_result(event["source"], event["destination"], "Monitör olayı", event["diagnosis"], *history)
                for closed in monitor.history:
                    if closed["id"] == event["id"]:
                        closed["diagnosis"] = event["diagnosis"]
                        closed["diagnosed_at"] = event["diagnosed_at"]
                task = None
                next_diagnosis = time.monotonic() + 30
            if configured and status["state"] == "watching" and task is None:
                if time.monotonic() >= next_diagnosis:
                    for pair in status["pairs"]:
                        candidate = pair.get("event")
                        if candidate and "diagnosis" not in candidate:
                            event = candidate
                            task = worker.submit(diagnose_and_fix, event["source"],
                                                 event["destination"], event["trigger"])
                            break
            status["agent_state"] = "running" if task else ("ready" if configured else "unconfigured")
            temporary.write_text(json.dumps(status), encoding="utf-8")
            temporary.replace(STATUS_PATH)
            stop.wait(monitor.interval)


if __name__ == "__main__":
    main()
