import json
import subprocess
import time


def run_on_node(node, *args):
    with node.popen(list(args), text=True) as process:
        try:
            output, error = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, args, output, error)
    return output


def interface_state(interface):
    output = run_on_node(interface.node, "/usr/sbin/ip", "-j", "-s",
                         "link", "show", "dev", interface.name)
    return json.loads(output)[0]


def inspect_interfaces(network):
    by_namespace = {}
    for link in network.links:
        for interface in (link.intf1, link.intf2):
            node = interface.node
            namespace = node.pid if node.inNamespace else None
            if namespace not in by_namespace:
                by_namespace[namespace] = (node, [])
            by_namespace[namespace][1].append(interface)

    measurements = {}
    for node, interfaces in by_namespace.values():
        output = run_on_node(node, "/usr/sbin/ip", "-j", "-s", "link", "show")
        observed_at = time.time()
        by_name = {entry["ifname"]: entry for entry in json.loads(output)}
        for interface in interfaces:
            info = by_name.get(interface.name)
            if info is None:
                continue
            flags = info.get("flags", [])
            stats = info.get("stats64", info.get("stats", {}))
            measurements[interface.name] = {
                "node": interface.node.name,
                "port": interface.node.ports[interface],
                "admin_up": "UP" in flags,
                "carrier": "LOWER_UP" in flags,
                "operstate": info.get("operstate"),
                "mac": info.get("address"),
                "counters": {
                    key: {name: value for name, value in stats.get(key, {}).items()
                          if name in ("packets", "bytes", "errors", "dropped")}
                    for key in ("rx", "tx")
                },
                "observed_at": observed_at,
            }
    return measurements


def link_interfaces(network, left, right):
    for link in network.links:
        names = (link.intf1.name, link.intf2.name)
        if names == (left, right):
            return link.intf1, link.intf2
        if names == (right, left):
            return link.intf2, link.intf1
    raise ValueError(f"Lab linki bulunamadı: {left!r} <-> {right!r}")
