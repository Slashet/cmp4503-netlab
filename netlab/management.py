import json
import subprocess

from .changes import plan_switch_add
from .storage import save_topology


def checked_switch_dpids(topology):
    dpids = topology.get("switch_dpids")
    if dpids is None:
        return {}
    if not isinstance(dpids, dict) or dpids.keys() != set(topology["switches"]):
        raise ValueError("switch_dpids alanında her switch için bir DPID bulunmalı.")
    result = {}
    for name, dpid in dpids.items():
        if not isinstance(dpid, str) or len(dpid) != 16 or any(
            char not in "0123456789abcdefABCDEF" for char in dpid
        ) or int(dpid, 16) == 0:
            raise ValueError(f"{name} için geçersiz DPID.")
        result[name] = dpid.lower()
    if len(set(result.values())) != len(result):
        raise ValueError("Switch DPID değerleri tekil olmalı.")
    return result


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

    addresses = {node.name: node.dpid for node in network.switches}
    used = set(addresses.values())
    dpid = next(f"{number:016x}" for number in range(1, len(used) + 2)
                if f"{number:016x}" not in used)
    updated["switch_dpids"] = {**addresses, name: dpid}
    checked_switch_dpids(updated)
    switch = network.addSwitch(name, dpid=dpid, batch=False)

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
