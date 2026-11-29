import re
import signal
from threading import Event

from .live import serve_topology
from .live_host import checked_host_ips


def run_lab(topology, *, topology_path, background=False):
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

    addresses = checked_host_ips(topology)
    for host in topology["hosts"]:
        if host in addresses:
            plan.addHost(host, ip=addresses[host])
        else:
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

    stop_requested = Event()

    def request_stop(signum, frame):
        stop_requested.set()

    if background:
        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

    try:
        network.build()
        network.start()

        if background:
            serve_topology(network, topology, topology_path, stop_requested)
        else:
            CLI(network)
    finally:
        network.stop()
        if background:
            print("Mininet ağı kapatıldı.", flush=True)