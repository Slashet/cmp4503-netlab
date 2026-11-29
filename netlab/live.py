import json
import socket
from pathlib import Path


SOCKET_PATH = Path("/run/cmp4503-netlab/show.sock")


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


def serve_topology(network, stop_requested):
    SOCKET_PATH.parent.mkdir(mode=0o755, parents=True, exist_ok=True)

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(SOCKET_PATH))

        try:
            # Yerel kullanıcılar bu uçtan yalnızca topolojiyi okuyabilir.
            SOCKET_PATH.chmod(0o666)
            server.listen()
            server.settimeout(0.5)
            print("Mininet ağı ve canlı topoloji sorgusu hazır.", flush=True)

            while not stop_requested.is_set():
                try:
                    connection, _ = server.accept()
                except TimeoutError:
                    continue

                with connection:
                    connection.settimeout(2)
                    topology = snapshot_topology(network)
                    payload = json.dumps(topology).encode("utf-8")

                    try:
                        connection.sendall(payload)
                    except (BrokenPipeError, ConnectionResetError, TimeoutError):
                        continue
        finally:
            SOCKET_PATH.unlink(missing_ok=True)


def fetch_live_topology():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(SOCKET_PATH))

        with client.makefile("r", encoding="utf-8") as response:
            return json.load(response)