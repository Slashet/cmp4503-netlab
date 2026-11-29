import re

def run_lab(topology):
    from mininet.cli import CLI
    from mininet.net import Mininet
    from mininet.node import OVSBridge
    from mininet.topo import Topo

    plan = Topo()

    for name in topology["switches"] + topology["hosts"]:
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name):
            raise ValueError(f"Mininet için geçersiz cihaz adı: {name!r}")

    for number, switch in enumerate(topology["switches"], start=1):
        plan.addSwitch(switch, dpid=f"{number:016x}")

    for host in topology["hosts"]:
        plan.addHost(host)

    for link in topology.get("links", []):
        plan.addLink(
            link["left"],
            link["right"],
            port1=link["left_port"],
            port2=link["right_port"],
        )

    network = Mininet(
        topo=plan,
        switch=OVSBridge,
        controller=None,
        build=False,
    )

    try:
        network.build()
        network.start()
        CLI(network)
    finally:
        network.stop()