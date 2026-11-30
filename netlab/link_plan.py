from .validation import validate_topology


def validate_switch_forest(topology):
    parent = {name: name for name in topology["switches"]}

    def root(name):
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    for link in topology.get("links", []):
        left, right = link["left"], link["right"]
        if left in parent and right in parent:
            first, second = root(left), root(right)
            if first == second:
                raise ValueError(f"Switch bağlantısı L2 döngüsü oluşturuyor: {left} <-> {right}")
            parent[first] = second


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
    validate_switch_forest(updated)

    return updated
