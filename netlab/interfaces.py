import json
import subprocess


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


def link_interfaces(network, left, right):
    for link in network.links:
        names = (link.intf1.name, link.intf2.name)
        if names == (left, right):
            return link.intf1, link.intf2
        if names == (right, left):
            return link.intf2, link.intf1
    raise ValueError(f"Lab linki bulunamadı: {left!r} <-> {right!r}")
