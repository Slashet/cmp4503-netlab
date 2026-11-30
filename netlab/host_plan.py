import re

from .link_plan import first_free_switch_port
from .validation import validate_topology


def plan_host_add(topology, host_name, switch_name):
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", host_name):
        raise ValueError(f"Geçersiz host adı: {host_name!r}")

    if host_name in topology["hosts"] or host_name in topology["switches"]:
        raise ValueError(f"'{host_name}' cihaz adı zaten kullanılıyor.")

    updated = {**topology, "hosts": [*topology["hosts"], host_name]}
    return plan_host_link(updated, host_name, switch_name)


def plan_host_link(topology, host_name, switch_name):
    if host_name not in topology["hosts"]:
        raise ValueError(f"Host bulunamadı: {host_name}")
    if switch_name not in topology["switches"]:
        raise ValueError(f"Switch bulunamadı: {switch_name}")
    if any(host_name in (link["left"], link["right"]) for link in topology.get("links", [])):
        raise ValueError(f"{host_name} zaten bağlı.")

    switch_port = first_free_switch_port(topology, switch_name)

    for interface_name in (f"{host_name}-eth0", f"{switch_name}-eth{switch_port}"):
        if len(interface_name.encode("utf-8")) > 15:
            raise ValueError(f"Linux arayüz adı çok uzun: {interface_name}")

    new_link = {
        "left": host_name,
        "left_port": 0,
        "right": switch_name,
        "right_port": switch_port,
    }

    updated = topology.copy()
    updated["links"] = [*topology.get("links", []), new_link]

    validate_topology(updated)
    return updated
