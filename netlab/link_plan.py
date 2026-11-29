from .validation import validate_topology


def first_free_switch_port(topology, switch_name):
    used_ports = set()

    for link in topology.get("links", []):
        for side in ("left", "right"):
            if link[side] == switch_name:
                used_ports.add(link[f"{side}_port"])

    port = 1
    while port in used_ports:
        port += 1

    return port


def plan_switch_link(topology, left, right):
    if left == right:
        raise ValueError("Bir switch'i kendisine bağlayamazsın.")

    for name in (left, right):
        if name not in topology["switches"]:
            raise ValueError(f"Switch bulunamadı: {name}")

    links = topology.get("links", [])

    for link in links:
        if {link["left"], link["right"]} == {left, right}:
            raise ValueError(f"{left} ile {right} arasında zaten bağlantı var.")

    new_link = {
        "left": left,
        "left_port": first_free_switch_port(topology, left),
        "right": right,
        "right_port": first_free_switch_port(topology, right),
    }

    updated = topology.copy()
    updated["links"] = [*links, new_link]
    validate_topology(updated)

    return updated