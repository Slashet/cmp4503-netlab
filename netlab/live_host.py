import json
import socket
from ipaddress import IPv4Interface

from .addressing import LAB_NETWORK, next_host_address
from .host_plan import plan_host_add, plan_host_link
from .live_link import ovs
from .storage import save_topology


def checked_host_ips(topology):
    """Kayıtlı IP haritasını doğrula. Eski topolojilerde bu alan bulunmayabilir."""
    addresses = topology.get("host_ips")

    if addresses is None:
        return {}

    if not isinstance(addresses, dict) or set(addresses) != set(topology["hosts"]):
        raise ValueError("host_ips alanında her host için bir adres bulunmalı.")

    checked = {}
    used = set()

    for name, value in addresses.items():
        if not isinstance(value, str):
            raise ValueError(f"{name} için IP adresi metin olmalı.")

        interface = IPv4Interface(value)
        if interface.network != LAB_NETWORK:
            raise ValueError(f"{name} için beklenen ağ: {LAB_NETWORK}")

        ip = interface.ip
        if ip in (LAB_NETWORK.network_address, LAB_NETWORK.broadcast_address):
            raise ValueError(f"{name} için kullanılamayan host adresi: {ip}")
        if ip in used:
            raise ValueError(f"Birden fazla host aynı IP adresini kullanıyor: {ip}")

        used.add(ip)
        checked[name] = str(interface)

    return checked


def live_host_ips(network):
    addresses = {}

    for host in network.hosts:
        interface = host.defaultIntf()
        if interface is not None and interface.IP():
            addresses[host.name] = f"{interface.IP()}/{interface.prefixLen}"
        elif host.params.get("ip"):
            addresses[host.name] = str(IPv4Interface(host.params["ip"]))
        else:
            raise ValueError(f"{host.name} için canlı IPv4 adresi okunamadı.")

    return addresses


def add_live_host(network, topology, topology_path, host_name, switch_name):
    updated = plan_host_add(topology, host_name, switch_name)
    addresses = live_host_ips(network)
    address = next_host_address(addresses.values())
    updated["host_ips"] = {**addresses, host_name: address}
    checked_host_ips(updated)
    host = network.addHost(host_name, ip=address)
    try:
        attach_host(network, topology_path, updated, host, address)
    except Exception:
        network.delHost(host)
        raise
    return updated


def attach_live_host(network, topology, topology_path, host_name, switch_name):
    updated = plan_host_link(topology, host_name, switch_name)
    updated["host_ips"] = live_host_ips(network)
    checked_host_ips(updated)
    attach_host(network, topology_path, updated, network.get(host_name), updated["host_ips"][host_name])
    return updated


def attach_host(network, topology_path, updated, host, address):
    spec = updated["links"][-1]
    switch_port = spec["right_port"]
    switch_name = spec["right"]
    switch_interface = f"{switch_name}-eth{switch_port}"
    host_interface = f"{host.name}-eth0"

    existing = {name for _, name in socket.if_nameindex()}
    for name in (switch_interface, host_interface):
        if name in existing:
            raise ValueError(f"Linux arayüzü zaten mevcut: {name}")

    switch = network.get(switch_name)
    link = None
    attached = False

    try:
        link = network.addLink(host, switch, port1=0, port2=switch_port)

        ovs(
            "add-port", switch_name, switch_interface,
            "--", "set", "Interface", switch_interface,
            f"ofport_request={switch_port}",
        )
        attached = True

        if ovs("get", "Interface", switch_interface, "ofport") != str(switch_port):
            raise ValueError(f"{switch_interface} için beklenen OVS portu atanamadı.")

        host.configDefault()

        # Hostun kendi Linux ortamında gerçekten atanmış adresi kontrol et.
        output = host.cmd("ip", "-j", "-4", "addr", "show", "dev", host_interface)
        interfaces = json.loads(output)
        actual = {
            f"{entry['local']}/{entry['prefixlen']}"
            for interface in interfaces
            for entry in interface.get("addr_info", [])
            if entry.get("family") == "inet"
        }
        if address not in actual:
            raise ValueError(f"{host.name} üzerinde {address} doğrulanamadı.")

        save_topology(topology_path, updated)

    except Exception:
        try:
            if attached:
                ovs("--if-exists", "del-port", switch_name, switch_interface)
        finally:
            if link is not None:
                network.delLink(link)
        raise
