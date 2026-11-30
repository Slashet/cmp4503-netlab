import json
import signal
import socket
import struct
import sys
import time
from pathlib import Path


HEADER = struct.Struct("!16sQ")
REORDER_WINDOW = 4096
stopping = False


def stop(signum, frame):
    global stopping
    stopping = True


def publish(path, summary):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(summary), encoding="utf-8")
    temporary.replace(path)


def send(sock, spec, state, path):
    sock.bind((spec["source_ip"], 0))
    token = bytes.fromhex(spec["id"])
    padding = bytes(spec["size"] - HEADER.size)
    start = time.monotonic()
    updated = start
    while not stopping:
        sent = state["packets"]
        now = time.monotonic()
        if spec["count"] is not None and sent >= spec["count"]:
            return "count"
        if spec["duration"] is not None and now - start >= spec["duration"]:
            return "duration"
        due = start + sent / spec["rate"]
        if now < due:
            time.sleep(min(due - now, 0.1))
            continue
        sock.sendto(HEADER.pack(token, sent) + padding, (spec["destination_ip"], spec["port"]))
        state["packets"] += 1
        if now - updated >= 0.25:
            publish(path, state)
            updated = now
    return "stopped"


def receive(sock, spec, state, path):
    sock.bind((spec["destination_ip"], 0))
    sock.settimeout(0.1)
    state["port"] = sock.getsockname()[1]
    publish(path, state)
    updated = time.monotonic()
    token = bytes.fromhex(spec["id"])
    seen = set()
    highest, floor = -1, 0
    while not stopping:
        try:
            packet, peer = sock.recvfrom(65535)
        except TimeoutError:
            packet, peer = b"", ()
        if len(packet) == spec["size"] and peer[0] == spec["source_ip"]:
            packet_id, sequence = HEADER.unpack_from(packet)
            if packet_id == token:
                if sequence < floor:
                    state["late"] += 1
                elif sequence in seen:
                    state["duplicates"] += 1
                else:
                    seen.add(sequence)
                    state["packets"] += 1
                    highest = max(highest, sequence)
                    if highest - floor >= 2 * REORDER_WINDOW:
                        floor = highest - REORDER_WINDOW
                        seen = {number for number in seen if number >= floor}
        now = time.monotonic()
        if now - updated >= 0.25:
            publish(path, state)
            updated = now
    return "stopped"


def main():
    role, directory = sys.argv[1:]
    directory = Path(directory)
    spec = json.loads((directory / "spec.json").read_text(encoding="utf-8"))
    path = directory / f"{role}.json"
    signal.signal(signal.SIGTERM, stop)
    state = {"packets": 0, "reason": None, "duplicates": 0, "late": 0}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            state["reason"] = (send if role == "tx" else receive)(sock, spec, state, path)
    except OSError as error:
        state["reason"] = "error"
        state["error"] = str(error)
    publish(path, state)


if __name__ == "__main__":
    main()
