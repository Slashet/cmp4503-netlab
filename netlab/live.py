import json
import selectors
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path

from .management import add_live_switch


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


def send_json(connection, value):
    connection.sendall(json.dumps(value).encode("utf-8"))


def read_admin_request(connection):
    with connection.makefile("rb") as stream:
        line = stream.readline(513)

    if len(line) > 512 or not line.endswith(b"\n"):
        raise ValueError("Geçersiz veya çok uzun yönetim isteği.")

    request = json.loads(line)
    if not isinstance(request, dict) or request.get("action") != "switch.add":
        raise ValueError("Bilinmeyen yönetim işlemi.")

    name = request.get("name")
    if not isinstance(name, str):
        raise ValueError("Switch adı metin olmalı.")

    return name


def serve_topology(network, topology, topology_path, stop_requested):
    RUN_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)

    with ExitStack() as stack:
        show_server = open_listener(stack, SHOW_SOCKET, 0o666)
        admin_server = open_listener(stack, ADMIN_SOCKET, 0o600)

        selector = stack.enter_context(selectors.DefaultSelector())
        selector.register(show_server, selectors.EVENT_READ, "show")
        selector.register(admin_server, selectors.EVENT_READ, "admin")
        print("Mininet ağı ve yönetim kanalı hazır.", flush=True)

        while not stop_requested.is_set():
            for key, _ in selector.select(timeout=0.5):
                connection, _ = key.fileobj.accept()

                with connection:
                    connection.settimeout(2)
                    try:
                        if key.data == "show":
                            reply = snapshot_topology(network)
                        else:
                            name = read_admin_request(connection)
                            topology = add_live_switch(
                                network, topology, topology_path, name
                            )
                            reply = {"ok": True, "message": f"{name} eklendi."}
                    except (ValueError, OSError, subprocess.SubprocessError) as error:
                        reply = {"ok": False, "error": str(error)}

                    try:
                        send_json(connection, reply)
                    except OSError:
                        # İstemci ayrılmış olsa da servis çalışmaya devam eder.
                        continue


def fetch_live_topology():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(SHOW_SOCKET))
        with client.makefile("r", encoding="utf-8") as response:
            return json.load(response)


def request_switch_add(name):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(15)
        client.connect(str(ADMIN_SOCKET))
        request = {"action": "switch.add", "name": name}
        client.sendall(json.dumps(request).encode("utf-8") + b"\n")

        with client.makefile("r", encoding="utf-8") as response:
            result = json.load(response)

    if not result["ok"]:
        raise ValueError(result["error"])
    return result["message"]