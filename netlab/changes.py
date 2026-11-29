import re

from .validation import validate_topology


def plan_switch_add(topology, name):
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name):
        raise ValueError(f"Geçersiz switch adı: {name!r}")

    updated = topology.copy()
    updated["switches"] = [*topology["switches"], name]

    validate_topology(updated)
    return updated