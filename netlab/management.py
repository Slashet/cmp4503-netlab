import json
import subprocess

from .changes import plan_switch_add
from .storage import save_topology


def check_switch_name_available(name):
    if len(name.encode("ascii")) > 15:
        raise ValueError("Switch adı en fazla 15 bayt olabilir.")

    result = subprocess.run(
        ["ip", "-j", "link", "show"],
        check=True,
        capture_output=True,
        text=True,
    )
    interfaces = json.loads(result.stdout)

    if any(interface["ifname"] == name for interface in interfaces):
        raise ValueError(f"Linux üzerinde '{name}' adlı bir ağ arayüzü zaten var.")

    result = subprocess.run(
        ["ovs-vsctl", "list-br"],
        check=True,
        capture_output=True,
        text=True,
    )

    if name in result.stdout.splitlines():
        raise ValueError(f"Open vSwitch üzerinde '{name}' adlı bir bridge zaten var.")


def add_live_switch(network, topology, topology_path, name):
    updated = plan_switch_add(topology, name)
    check_switch_name_available(name)

    number = len(updated["switches"])
    switch = network.addSwitch(name, dpid=f"{number:016x}", batch=False)

    try:
        switch.start(network.controllers)

        subprocess.run(
            ["ovs-vsctl", "br-exists", name],
            check=True,
            capture_output=True,
        )

        save_topology(topology_path, updated)

    except Exception:
        network.delSwitch(switch)
        raise

    return updated