from .live_host import checked_host_ips, live_host_ips
from .live_link import ovs
from .management import checked_switch_dpids
from .storage import save_topology


def endpoints(spec):
    return tuple(sorted(f"{spec[side]}-eth{spec[f'{side}_port']}" for side in ("left", "right")))


def ovs_ports(network, links):
    return [(interface.node.name, interface.name, interface.node.ports[interface])
            for link in links for interface in (link.intf1, link.intf2)
            if interface.node in network.switches]


def detach_ports(ports):
    if ports:
        args = [arg for bridge, name, _ in ports for arg in ("--", "--if-exists", "del-port", bridge, name)]
        ovs(*args)


def reattach_ports(ports):
    if ports:
        args = [arg for bridge, name, port in ports for arg in (
            "--", "add-port", bridge, name, "--", "set", "Interface", name, f"ofport_request={port}",
        )]
        ovs(*args)
        for _, name, port in ports:
            if ovs("get", "Interface", name, "ofport") != str(port):
                raise ValueError(f"{name} için OVS portu geri yüklenemedi.")


def remove_live(network, topology, topology_path, request, faults, traffic, pending):
    target = request["action"].split(".")[0]
    links = topology.get("links", [])
    field = f"{target}es" if target == "switch" else f"{target}s"
    name = None
    if target == "link":
        left, right = request.get("left"), request.get("right")
        if not isinstance(left, str) or not isinstance(right, str) or left == right:
            raise ValueError("İki farklı lab arayüzü gerekli.")
        key = tuple(sorted((left, right)))
        removed = {endpoints(spec) for spec in links if endpoints(spec) == key}
        if not removed:
            return topology, {"removed": False, "links": []}
    else:
        name, cascade = request.get("name"), request.get("cascade")
        if not isinstance(name, str) or type(cascade) is not bool:
            raise ValueError("Geçerli bir cihaz adı ve cascade seçeneği gerekli.")
        if name not in topology[field]:
            return topology, {"removed": False, "name": name, "links": []}
        removed = {endpoints(spec) for spec in links if name in (spec["left"], spec["right"])}
        if removed and not cascade:
            listing = ", ".join(" <-> ".join(pair) for pair in sorted(removed))
            raise ValueError(f"Bağlı linkler var. --cascade ile onayla: {listing}")

    if removed.intersection(faults.active):
        raise ValueError("Kaldırılacak linkin arızasını önce geri al.")
    if removed and traffic.active:
        raise ValueError("Bağlantı kaldırmadan önce etkin UDP akışlarını bitir veya durdur.")
    if pending:
        raise ValueError("Ölçüm sürüyor. Silmeyi tekrar dene.")

    live_links = {tuple(sorted((link.intf1.name, link.intf2.name))): link for link in network.links}
    if not removed.issubset(live_links):
        raise ValueError("Canlı linkler ve kayıtlı topoloji uyuşmuyor.")
    live = [live_links[pair] for pair in sorted(removed)]
    updated = {**topology, "links": [spec for spec in links if endpoints(spec) not in removed]}
    if name is not None:
        updated[field] = [device for device in topology[field] if device != name]
    updated["host_ips"] = {host: address for host, address in live_host_ips(network).items()
                           if host in updated["hosts"]}
    checked_host_ips(updated)
    if target == "switch":
        updated["switch_dpids"] = {node.name: node.dpid for node in network.switches if node.name != name}
        checked_switch_dpids(updated)

    ports = ovs_ports(network, live)
    detach_ports(ports)
    try:
        save_topology(topology_path, updated)
    except Exception:
        try:
            reattach_ports(ports)
        except Exception as recovery:
            raise RuntimeError("OVS portları geri yüklenemedi. Lab kayıtlı topolojiden yeniden kurulacak.") from recovery
        raise

    try:
        for host in network.hosts:
            if host.name in updated["host_ips"]:
                host.params["ip"] = updated["host_ips"][host.name]
        for link in live:
            network.delLink(link)
        if target == "host":
            network.delHost(network.get(name))
        elif target == "switch":
            network.delSwitch(network.get(name))
            if name in ovs("list-br").splitlines():
                raise ValueError(f"{name} bridge'i kaldırılamadı.")
    except Exception as error:
        raise RuntimeError("Canlı topoloji güncellenemedi. Lab kayıtlı topolojiden yeniden kurulacak.") from error

    return updated, {"removed": True, "name": name, "links": sorted(removed)}
