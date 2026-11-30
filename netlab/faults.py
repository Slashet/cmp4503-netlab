import json
import os
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from .interfaces import interface_state, link_interfaces, run_on_node


AUDIT_PATH = Path("/var/lib/cmp4503-netlab/operator/faults.jsonl")
HANDLE = "4245:"


def log_fault(event, record):
    AUDIT_PATH.parent.mkdir(mode=0o700, exist_ok=True)
    data = {**record, "event": event, "at": time.time()}
    fd = os.open(AUDIT_PATH, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(data) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def qdiscs(interface):
    return json.loads(run_on_node(interface.node, "/usr/sbin/tc", "-j",
                                  "qdisc", "show", "dev", interface.name))


def set_link(interface, state):
    run_on_node(interface.node, "/usr/sbin/ip", "link", "set", "dev", interface.name, state)


def remove_effect(interface, kind):
    if kind == "down":
        set_link(interface, "up")
    elif any(q.get("handle") == HANDLE and q["kind"] == "netem" for q in qdiscs(interface)):
        run_on_node(interface.node, "/usr/sbin/tc", "qdisc", "del", "dev", interface.name,
                    "root", "handle", HANDLE)


class Faults:
    def __init__(self, network):
        self.network = network
        self.active = {}

    def handle(self, request):
        action = request["action"]
        if action == "fault.show":
            return [entry["record"] for entry in self.active.values()]

        left, right = link_interfaces(self.network, request.get("left"), request.get("right"))
        key = tuple(sorted((left.name, right.name)))
        if action == "fault.clear":
            return {"restored": self.restore(key, "cleared")}
        return self.apply(key, left, right, request)

    def apply(self, key, left, right, request):
        if key in self.active:
            raise ValueError("Bu linkte etkin bir arıza var. Önce geri al.")

        kind, value = request.get("kind"), request.get("value")
        direction, duration = request.get("direction"), request.get("duration")
        if direction not in ("left", "right", "both"):
            raise ValueError("Geçersiz arıza yönü.")
        if duration is not None and (type(duration) not in (int, float) or not 0 < duration <= 3600):
            raise ValueError("Süre 0 ile 3600 saniye arasında olmalı.")

        if kind == "down":
            if direction != "both" or value is not None:
                raise ValueError("Link kopması iki yönlüdür ve değer almaz.")
            effect = None
        elif kind in ("loss", "delay"):
            maximum, unit = (100, "%") if kind == "loss" else (1000, "ms")
            if type(value) not in (int, float) or not 0 < value <= maximum:
                raise ValueError(f"Arıza değeri 0 ile {maximum}{unit} arasında olmalı.")
            effect = (kind, f"{value:.6f}{unit}")
        else:
            raise ValueError("Bilinmeyen arıza türü.")

        endpoints = {"left": (left,), "right": (right,), "both": (left, right)}[direction]
        for interface in endpoints:
            if kind == "down" and "UP" not in interface_state(interface)["flags"]:
                raise ValueError(f"{interface.name} zaten kapalı.")
            if effect and any(q.get("root") and q["kind"] != "noqueue" for q in qdiscs(interface)):
                raise ValueError(f"{interface.name} üzerinde başka bir kuyruk disiplini var.")

        record = {"id": uuid4().hex, "left": left.name, "right": right.name,
                  "kind": kind, "value": value, "direction": direction, "duration": duration}
        entry = {"record": record, "endpoints": [], "deadline": None}
        try:
            for interface in endpoints:
                if effect:
                    run_on_node(interface.node, "/usr/sbin/tc", "qdisc", "add", "dev",
                                interface.name, "root", "handle", HANDLE, "netem", *effect)
                else:
                    set_link(interface, "down")
                entry["endpoints"].append(interface)
                self.active[key] = entry
            record["applied_at"] = time.time()
            if duration is not None:
                entry["deadline"] = time.monotonic() + duration
            log_fault("applied", record)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.restore(key, "rolled_back")
            raise
        return record

    def restore(self, key, event):
        entry = self.active.get(key)
        if entry is None:
            return False
        record = entry["record"]
        for interface in entry["endpoints"][:]:
            remove_effect(interface, record["kind"])
            entry["endpoints"].remove(interface)
        del self.active[key]
        log_fault(event, record)
        return True

    def expire(self):
        for key, entry in list(self.active.items()):
            deadline = entry["deadline"]
            if deadline is not None and time.monotonic() >= deadline:
                try:
                    self.restore(key, "expired")
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    entry["deadline"] = time.monotonic() + 1
                    print(f"Arıza geri alınamadı: {error}", flush=True)
