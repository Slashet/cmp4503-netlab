import json
import selectors
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from .faults import Faults, autofix_enabled
from .interfaces import inspect_interfaces
from .live_link import add_live_link
from .live_host import add_live_host, attach_live_host, live_host_ips
from .live_ping import measure_ping, prepare_ping
from .management import add_live_switch
from .passive import PassiveCapture
from .removal import remove_live
from .traffic import Traffic


RUN_DIR = Path("/run/cmp4503-netlab")
SHOW_SOCKET = RUN_DIR / "show.sock"
ADMIN_SOCKET = RUN_DIR / "admin.sock"
MEASURE_SOCKET = RUN_DIR / "measure.sock"


def snapshot_topology(network):
    links = []

    for link in network.links:
        left = link.intf1
        right = link.intf2
        links.append({
            "left": left.node.name,
            "left_port": left.node.ports[left],
            "right": right.node.name,
            "right_port": right.node.ports[right],
        })

    return {
        "hosts": [host.name for host in network.hosts],
        "switches": [switch.name for switch in network.switches],
        "links": links,
    }


def open_listener(stack, path, mode):
    server = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
    server.bind(str(path))
    stack.callback(path.unlink, missing_ok=True)
    path.chmod(mode)
    server.listen()
    return server


def read_admin_request(connection):
    with connection.makefile("rb") as stream:
        line = stream.readline(513)

    if len(line) > 512 or not line.endswith(b"\n"):
        raise ValueError("Geçersiz veya çok uzun yönetim isteği.")

    request = json.loads(line)
    if not isinstance(request, dict):
        raise ValueError("Yönetim isteği bir JSON nesnesi olmalı.")

    return request


def apply_admin_request(network, topology, topology_path, request, faults, traffic, pending):
    action = request.get("action")
    if action in ("host.remove", "switch.remove", "link.remove"):
        return remove_live(network, topology, topology_path, request, faults, traffic, pending)
    if action in ("fault.apply", "fault.clear", "fault.show"):
        return topology, faults.handle(request)

    if action in ("traffic.start", "traffic.stop", "traffic.list"):
        return topology, traffic.handle(request)


    if action == "switch.add":
        name = request.get("name")
        if not isinstance(name, str):
            raise ValueError("Switch adı metin olmalı.")

        updated = add_live_switch(network, topology, topology_path, name)
        return updated, f"{name} eklendi."

    if action == "host.add":
        name = request.get("name")
        switch = request.get("switch")
        if not isinstance(name, str) or not isinstance(switch, str):
            raise ValueError("Host ve switch adları metin olmalı.")

        updated = add_live_host(network, topology, topology_path, name, switch)
        address = updated["host_ips"][name]
        return updated, f"{name}, {switch} switch'ine {address} adresiyle eklendi."

    if action == "link.add":
        left = request.get("left")
        right = request.get("right")
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError("İki switch adı da metin olmalı.")

        if left in topology["hosts"] or right in topology["hosts"]:
            host, switch = (left, right) if left in topology["hosts"] else (right, left)
            updated = attach_live_host(network, topology, topology_path, host, switch)
        else:
            updated = add_live_link(network, topology, topology_path, left, right)
        link = updated["links"][-1]
        message = (
            f"{link['left']}-eth{link['left_port']} <-> "
            f"{link['right']}-eth{link['right_port']} eklendi."
        )
        return updated, message

    raise ValueError("Bilinmeyen yönetim işlemi.")


def send_reply(connection, result=None, error=None):
    with connection:
        if error is None:
            reply = {"ok": True, "message": result}
        else:
            detail = getattr(error, "stderr", None)
            if isinstance(detail, bytes):
                detail = detail.decode("utf-8", errors="replace")
            reply = {"ok": False, "error": (detail or str(error)).strip()}
        try:
            connection.sendall(json.dumps(reply).encode("utf-8"))
        except OSError:
            pass


def inspection(network, capture, traffic, lab_id):
    return {
        "lab_id": lab_id,
        "topology": snapshot_topology(network),
        "addresses": {host.name: host.IP() for host in network.hosts if host.defaultIntf()},
        "host_cidrs": live_host_ips(network),
        "switch_dpids": {switch.name: switch.dpid for switch in network.switches},
        "interfaces": inspect_interfaces(network),
        "passive": capture.report(),
        "flows": traffic.list(),
    }


def serve_topology(network, topology, topology_path, stop_requested):
    RUN_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    faults = Faults(network)
    lab_id = uuid4().hex
    pending = {}

    with ExitStack() as stack:
        traffic = stack.enter_context(Traffic(network, RUN_DIR))
        capture = stack.enter_context(PassiveCapture())
        worker = ThreadPoolExecutor(max_workers=1)
        stack.callback(worker.shutdown, cancel_futures=True)
        selector = stack.enter_context(selectors.DefaultSelector())
        for path, mode in ((SHOW_SOCKET, 0o666), (MEASURE_SOCKET, 0o666), (ADMIN_SOCKET, 0o600)):
            server = open_listener(stack, path, mode)
            selector.register(server, selectors.EVENT_READ, path)
        def close_measurements():
            for connection in pending.values():
                connection.close()

        stack.callback(close_measurements)
        print("Mininet ağı ve yönetim kanalı hazır.", flush=True)

        while not stop_requested.is_set():
            capture.follow(network)
            faults.expire()
            traffic.update()
            for task, connection in list(pending.items()):
                if task.done():
                    del pending[task]
                    try:
                        send_reply(connection, result=task.result())
                    except (ValueError, OSError, subprocess.SubprocessError) as error:
                        send_reply(connection, error=error)

            for key, _ in selector.select(timeout=0.1):
                connection, _ = key.fileobj.accept()
                connection.settimeout(0.15 if key.data != ADMIN_SOCKET else 2)
                try:
                    if key.data == SHOW_SOCKET:
                        with connection:
                            connection.sendall(json.dumps(snapshot_topology(network)).encode("utf-8"))
                        continue
                    request = read_admin_request(connection)
                    action = request.get("action")
                    if action == "ping":
                        if len(pending) >= 4:
                            raise ValueError("Ölçüm kuyruğu dolu.")
                        args = prepare_ping(network, request)
                        pending[worker.submit(measure_ping, *args)] = connection
                        continue
                    if key.data == MEASURE_SOCKET:
                        if action == "remedy":
                            # shortcut: any local user may send this while autofix is on; it only
                            # restores links, which autofix would do anyway. Add SO_PEERCRED if that changes.
                            if not autofix_enabled():
                                raise ValueError("Otomatik çözüm kapalı.")
                            result = faults.remedy(request)
                        elif action != "inspect":
                            raise ValueError("Ölçüm kanalında bu işleme izin verilmiyor.")
                        else:
                            result = inspection(network, capture, traffic, lab_id)
                    else:
                        topology, result = apply_admin_request(
                            network, topology, topology_path, request, faults, traffic, pending
                        )
                    send_reply(connection, result=result)
                except (ValueError, OSError, subprocess.SubprocessError) as error:
                    send_reply(connection, error=error)


def fetch_live_topology():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(SHOW_SOCKET))
        with client.makefile("r", encoding="utf-8") as response:
            return json.load(response)


def request_admin(request):
    return request_local(ADMIN_SOCKET, request)


def request_measure(request):
    return request_local(MEASURE_SOCKET, request)


def request_local(path, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(30)
        client.connect(str(path))
        client.sendall(json.dumps(request).encode("utf-8") + b"\n")

        with client.makefile("r", encoding="utf-8") as response:
            result = json.load(response)

    if not result["ok"]:
        raise ValueError(result["error"])
    return result["message"]
