import json
import subprocess
import sys
import time
from collections import deque
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .live_ping import resolve_host_pair
from .udp_probe import HEADER


DRAIN_SECONDS = 1.25
PROBE = Path(__file__).with_name("udp_probe.py").resolve()


def read_summary(path, role):
    try:
        return json.loads((path / f"{role}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Traffic:
    def __init__(self, network, run_dir):
        self.network = network
        self.run_dir = run_dir
        self.active = {}
        self.finished = deque(maxlen=64)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for flow in self.active.values():
            stop_process(flow["tx"])
            stop_process(flow["rx"])
            flow["directory"].cleanup()

    def handle(self, request):
        self.update()
        if request["action"] == "traffic.start":
            return self.start(request)
        if request["action"] == "traffic.list":
            return self.list()

        flow_id = request.get("id")
        if not isinstance(flow_id, str):
            raise ValueError("Akış kimliği metin olmalı.")
        flow = self.active.get(flow_id)
        if flow is None:
            for summary in self.finished:
                if summary["id"] == flow_id:
                    return summary
            raise ValueError("Akış bulunamadı.")
        if flow["tx"].poll() is None:
            flow["tx"].terminate()
        return self.summary(flow)

    def start(self, request):
        if len(self.active) >= 8:
            raise ValueError("En fazla 8 UDP akışı aynı anda çalışabilir.")
        source, destination = resolve_host_pair(
            self.network, request.get("source"), request.get("destination")
        )
        size, rate = request.get("size"), request.get("rate")
        count, duration = request.get("count"), request.get("duration")
        if type(size) is not int or not HEADER.size <= size <= 1400:
            raise ValueError(f"Paket boyutu {HEADER.size}–1400 bayt olmalı.")
        if type(rate) not in (int, float) or not 1 <= rate <= 200:
            raise ValueError("Hız saniyede 1–200 paket olmalı.")
        if count is not None and (type(count) is not int or not 1 <= count <= 20000):
            raise ValueError("Paket adedi 1–20000 arasında olmalı.")
        if duration is not None and (count is not None or type(duration) not in (int, float)
                                     or not 0 < duration <= 3600):
            raise ValueError("Süre 0–3600 saniye arasında olmalı ve adetle birlikte kullanılamaz.")
        flow_id = uuid4().hex
        spec = {"id": flow_id, "source": source.name, "destination": destination.name,
                "source_ip": str(IPv4Address(source.IP())),
                "destination_ip": str(IPv4Address(destination.IP())),
                "size": size, "rate": rate, "count": count, "duration": duration}

        directory = TemporaryDirectory(prefix="udp-", dir=self.run_dir)
        path = Path(directory.name)
        rx = None
        try:
            spec_path = path / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            rx = self.spawn(destination, "rx", path)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                status = read_summary(path, "rx")
                if "port" in status:
                    break
                if rx.poll() is not None:
                    raise ValueError(status.get("error", "UDP alıcısı başlatılamadı."))
                time.sleep(0.01)
            else:
                raise ValueError("UDP alıcısı zamanında hazır olmadı.")
            spec["port"] = status["port"]
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            tx = self.spawn(source, "tx", path)
        except (OSError, ValueError):
            if rx is not None:
                stop_process(rx)
            directory.cleanup()
            raise

        flow = {"spec": spec, "directory": directory, "tx": tx, "rx": rx, "drain": None,
                "started_at": time.time(), "path": path}
        self.active[flow_id] = flow
        return self.summary(flow)

    @staticmethod
    def spawn(host, role, path):
        return host.popen([sys.executable, "-B", str(PROBE), role, str(path)],
                          stdout=subprocess.DEVNULL, stderr=None)

    def summary(self, flow, finished=False):
        sent = read_summary(flow["path"], "tx")
        received = read_summary(flow["path"], "rx")
        tx_count, rx_count = sent.get("packets", 0), received.get("packets", 0)
        state = "finished" if finished else ("draining" if flow["drain"] else "running")
        error = sent.get("error") or received.get("error")
        reason = sent.get("reason") or "error"
        if finished and (error or flow["tx"].returncode or flow["rx"].returncode):
            reason = "error"
        loss = None
        if finished and reason != "error" and tx_count and 0 <= rx_count <= tx_count:
            loss = round(100 * (tx_count - rx_count) / tx_count, 2)
        return {**flow["spec"], "status": state, "started_at": flow["started_at"],
                "ended_at": time.time() if finished else None,
                "sent": tx_count, "received": rx_count, "loss_percent": loss,
                "duplicates": received.get("duplicates", 0), "late": received.get("late", 0),
                "reason": reason if finished else None, "error": error}

    def list(self):
        return [self.summary(flow) for flow in self.active.values()] + list(self.finished)

    def update(self):
        now = time.monotonic()
        for flow_id, flow in list(self.active.items()):
            if flow["rx"].poll() is not None:
                stop_process(flow["tx"])
                flow["drain"] = now
            if flow["tx"].poll() is not None and flow["drain"] is None:
                flow["drain"] = now + DRAIN_SECONDS
            if flow["drain"] is not None and now >= flow["drain"]:
                stop_process(flow["rx"])
                self.finished.append(self.summary(flow, finished=True))
                flow["directory"].cleanup()
                del self.active[flow_id]
