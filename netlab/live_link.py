import socket
import subprocess

from .link_plan import plan_switch_link
from .storage import save_topology


def ovs(*args):
    result = subprocess.run(
        ["ovs-vsctl", "--timeout=5", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def add_live_link(network, topology, topology_path, left, right):
    updated = plan_switch_link(topology, left, right)
    spec = updated["links"][-1]

    left_port = spec["left_port"]
    right_port = spec["right_port"]
    left_interface = f"{left}-eth{left_port}"
    right_interface = f"{right}-eth{right_port}"

    existing_interfaces = {name for _, name in socket.if_nameindex()}
    for name in (left_interface, right_interface):
        if len(name.encode("ascii")) > 15:
            raise ValueError(f"Linux arayüz adı çok uzun: {name}")
        if name in existing_interfaces:
            raise ValueError(f"Linux arayüzü zaten mevcut: {name}")

    link = network.addLink(
        network.get(left),
        network.get(right),
        port1=left_port,
        port2=right_port,
    )

    attached = False

    try:
        ovs(
            "add-port", left, left_interface,
            "--", "set", "Interface", left_interface,
            f"ofport_request={left_port}",
            "--", "add-port", right, right_interface,
            "--", "set", "Interface", right_interface,
            f"ofport_request={right_port}",
        )
        attached = True

        for interface, expected in (
            (left_interface, left_port),
            (right_interface, right_port),
        ):
            actual = ovs("get", "Interface", interface, "ofport")
            if actual != str(expected):
                raise ValueError(
                    f"{interface}: beklenen OVS portu {expected}, okunan {actual}."
                )

        save_topology(topology_path, updated)

    except Exception:
        try:
            if attached:
                ovs(
                    "--if-exists", "del-port", left, left_interface,
                    "--", "--if-exists", "del-port", right, right_interface,
                )
        finally:
            network.delLink(link)
        raise

    return updated