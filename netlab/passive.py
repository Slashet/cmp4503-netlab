import os
import selectors
import socket
import struct
import time
from collections import Counter
from threading import Event, Lock, Thread


MAX_ROWS = 256
SOL_PACKET = 263
PACKET_STATISTICS = 6
PROTOCOLS = {1: "icmp", 6: "tcp", 17: "udp"}


def packet_fields(frame):
    offset = 14
    ethertype = int.from_bytes(frame[12:14], "big")
    if ethertype in (0x8100, 0x88A8):
        ethertype = int.from_bytes(frame[16:18], "big")
        offset += 4
    if ethertype != 0x0800 or len(frame) < offset + 20:
        return ("other", None, None, None, None)
    transport = offset + (frame[offset] & 0x0F) * 4
    protocol = PROTOCOLS.get(frame[offset + 9], "ipv4")
    source = socket.inet_ntoa(frame[offset + 12:offset + 16])
    destination = socket.inet_ntoa(frame[offset + 16:offset + 20])
    source_port = destination_port = None
    fragment_offset = int.from_bytes(frame[offset + 6:offset + 8], "big") & 0x1FFF
    if protocol in ("tcp", "udp") and fragment_offset == 0 and len(frame) >= transport + 4:
        source_port, destination_port = struct.unpack_from("!HH", frame, transport)
    return protocol, source, destination, source_port, destination_port


def attach_capture(point, pid):
    with open("/proc/thread-self/ns/net", "rb") as original:
        if pid is not None:
            with open(f"/proc/{pid}/ns/net", "rb") as namespace:
                os.setns(namespace, os.CLONE_NEWNET)
        capture = None
        try:
            capture = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
            capture.bind((point, 0))
            capture.setblocking(False)
            return capture
        except OSError:
            if capture is not None:
                capture.close()
            raise
        finally:
            if pid is not None:
                os.setns(original, os.CLONE_NEWNET)


class PassiveCapture:
    def __init__(self):
        self.desired = {}
        self.snapshot = {}
        self.lock = Lock()
        self.stopping = Event()
        self.thread = Thread(target=self.run, name="lab-passive-capture")

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stopping.set()
        self.thread.join()

    def follow(self, network):
        desired = {}
        for link in network.links:
            point, peer = link.intf1, link.intf2
            if point.node.inNamespace and not peer.node.inNamespace:
                point, peer = peer, point
            pid = point.node.pid if point.node.inNamespace else None
            desired[point.name] = (peer.name, pid, id(point))
        with self.lock:
            self.desired = desired

    def report(self):
        with self.lock:
            return self.snapshot

    def run(self):
        with selectors.DefaultSelector() as selector:
            ports = {}
            frames, octets = Counter(), Counter()
            try:
                while not self.stopping.is_set():
                    self.collect(selector, ports, frames, octets)
            finally:
                for _, capture, _ in ports.values():
                    capture.close()

    def collect(self, selector, ports, frames, octets):
        with self.lock:
            desired = self.desired
        errors = {}
        for name, (link, capture, _) in list(ports.items()):
            if desired.get(name) != link:
                selector.unregister(capture)
                capture.close()
                del ports[name]
                for row in [row for row in frames if row[0] == name]:
                    del frames[row]
                    del octets[row]

        for name, link in desired.items():
            if name not in ports:
                try:
                    capture = attach_capture(name, link[1])
                except OSError as error:
                    errors[name] = str(error)
                    continue
                selector.register(capture, selectors.EVENT_READ, name)
                ports[name] = (link, capture, 0)

        buffer = bytearray(128)
        view = memoryview(buffer)
        for key, _ in selector.select(0.2):
            for _ in range(64):
                try:
                    length, _, _, address = key.fileobj.recvmsg_into([view], 0, socket.MSG_TRUNC)
                except BlockingIOError:
                    break
                except OSError as error:
                    # A port going down reports ENETDOWN once; capture resumes when it comes back up.
                    errors[key.data] = str(error)
                    break
                direction = "egress" if address[2] == socket.PACKET_OUTGOING else "ingress"
                row = (key.data, direction, *packet_fields(view[:min(length, len(buffer))]))
                if row not in frames and len(frames) >= MAX_ROWS:
                    row = (key.data, direction, "overflow", None, None, None, None)
                frames[row] += 1
                octets[row] += length

        points = {}
        for name, (link, capture, drops) in ports.items():
            _, lost = struct.unpack("II", capture.getsockopt(SOL_PACKET, PACKET_STATISTICS, 8))
            ports[name] = (link, capture, drops + lost)
            points[name] = {"peer": link[0], "capture_drops": drops + lost}
        rows = [
            dict(zip(("point", "direction", "protocol", "source_ip", "destination_ip",
                      "source_port", "destination_port"), row),
                 packets=count, bytes=octets[row])
            for row, count in frames.items()
        ]
        with self.lock:
            self.snapshot = {"observed_at": time.time(), "points": points,
                             "flows": rows, "errors": errors}
