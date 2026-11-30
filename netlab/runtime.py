import re
import signal
from threading import Event

from .addressing import LAB_NETWORK
from .live import serve_topology
from .live_host import checked_host_ips
from .link_plan import validate_switch_forest
from .management import checked_switch_dpids


def run_lab(topology, *, topology_path, background=False):
    from mininet.cli import CLI
    from mininet.net import Mininet
    from mininet.node import OVSBridge
    from mininet.topo import Topo
    from mininet.util import ipAdd

    plan = Topo()

    for name in topology["switches"] + topology["hosts"]:
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name):
            raise ValueError(f"Mininet için geçersiz cihaz adı: {name!r}")

    validate_switch_forest(topology)
    dpids = checked_switch_dpids(topology)
    for number, switch in enumerate(topology["switches"], start=1):
        plan.addSwitch(switch, dpid=dpids.get(switch, f"{number:016x}"))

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
        for number, host in enumerate(network.hosts, start=1):
            if not host.defaultIntf():
                # Mininet clears the configured IP when building a host with no ports.
                address = ipAdd(number, LAB_NETWORK.prefixlen, int(LAB_NETWORK.network_address))
                host.params["ip"] = addresses.get(host.name, f"{address}/{LAB_NETWORK.prefixlen}")
        network.start()

        if background:
            serve_topology(network, topology, topology_path, stop_requested)
        else:
            CLI(network)
    finally:
        network.stop()
        if background:
            print("Mininet ağı kapatıldı.", flush=True)
