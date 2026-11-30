import json
import selectors
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path

from .faults import Faults
from .live_link import add_live_link
from .live_host import add_live_host
from .live_ping import measure_ping
from .management import add_live_switch
from .traffic import Traffic


RUN_DIR = Path("/run/cmp4503-netlab")
SHOW_SOCKET = RUN_DIR / "show.sock"
ADMIN_SOCKET = RUN_DIR / "admin.sock"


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


def apply_admin_request(network, topology, topology_path, request, faults, traffic):
    action = request.get("action")
    if action == "ping":
        return topology, measure_ping(network, request)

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

        updated = add_live_link(network, topology, topology_path, left, right)
        link = updated["links"][-1]
        message = (
            f"{left}-eth{link['left_port']} <-> "
            f"{right}-eth{link['right_port']} eklendi."
        )
        return updated, message

    raise ValueError("Bilinmeyen yönetim işlemi.")


def serve_topology(network, topology, topology_path, stop_requested):
    RUN_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    faults = Faults(network)

    with ExitStack() as stack:
        traffic = stack.enter_context(Traffic(network, RUN_DIR))
        show_server = open_listener(stack, SHOW_SOCKET, 0o666)
        admin_server = open_listener(stack, ADMIN_SOCKET, 0o600)

        selector = stack.enter_context(selectors.DefaultSelector())
        selector.register(show_server, selectors.EVENT_READ, "show")
        selector.register(admin_server, selectors.EVENT_READ, "admin")
        print("Mininet ağı ve yönetim kanalı hazır.", flush=True)

        while not stop_requested.is_set():
            faults.expire()
            traffic.update()
            for key, _ in selector.select(timeout=0.2):
                connection, _ = key.fileobj.accept()

                with connection:
                    connection.settimeout(2)
                    try:
                        if key.data == "show":
                            reply = snapshot_topology(network)
                        else:
                            request = read_admin_request(connection)
                            topology, message = apply_admin_request(
                                network, topology, topology_path, request, faults, traffic
                            )
                            reply = {"ok": True, "message": message}
                    except subprocess.CalledProcessError as error:
                        detail = (error.stderr or "").strip()
                        reply = {"ok": False, "error": detail or str(error)}
                    except (ValueError, OSError, subprocess.SubprocessError) as error:
                        reply = {"ok": False, "error": str(error)}

                    try:
                        connection.sendall(json.dumps(reply).encode("utf-8"))
                    except OSError:
                        continue


def fetch_live_topology():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(SHOW_SOCKET))
        with client.makefile("r", encoding="utf-8") as response:
            return json.load(response)


def request_admin(request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(30)
        client.connect(str(ADMIN_SOCKET))
        client.sendall(json.dumps(request).encode("utf-8") + b"\n")

        with client.makefile("r", encoding="utf-8") as response:
            result = json.load(response)

    if not result["ok"]:
        raise ValueError(result["error"])
    return result["message"]
