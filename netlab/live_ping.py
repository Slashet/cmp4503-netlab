import os
import subprocess
from ipaddress import IPv4Address

from .ping import parse_ping_output


def resolve_host_pair(network, source, destination):
    hosts = {host.name: host for host in network.hosts}
    for name in (source, destination):
        if not isinstance(name, str) or name not in hosts:
            raise ValueError(f"Bilinmeyen lab hostu: {name!r}")
    if source == destination:
        raise ValueError("Kaynak ve hedef farklı hostlar olmalı.")
    if not hosts[source].defaultIntf() or not hosts[destination].defaultIntf():
        raise ValueError("Kaynak ve hedef host bir lab linkine bağlı olmalı.")
    return hosts[source], hosts[destination]


def prepare_ping(network, request):
    source, destination = resolve_host_pair(
        network, request.get("source"), request.get("destination")
    )
    count = request.get("count")
    if type(count) is not int or not 1 <= count <= 10:
        raise ValueError("Paket adedi 1–10 arasında bir tam sayı olmalı.")

    return source, destination.name, str(IPv4Address(destination.IP())), count


def measure_ping(source, destination, destination_ip, count):
    with source.popen(
        ["/usr/bin/ping", "-n", "-i", "0.2", "-W", "1", "-c", str(count), destination_ip],
        env={**os.environ, "LC_ALL": "C"},
        text=True,
    ) as process:
        try:
            output, errors = process.communicate(timeout=6)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise ValueError("Ping 6 saniyede tamamlanamadı.") from error

    # ping exits without a summary when the source host's own link is down.
    if process.returncode == 2 and errors.strip().endswith("Network is unreachable"):
        output, errors = f"{count} packets transmitted, 0 received", ""
    elif process.returncode not in (0, 1) or errors.strip():
        raise ValueError(f"Ping çalıştırılamadı: {errors.strip() or process.returncode}")

    return {
        "source": source.name,
        "destination": destination,
        "destination_ip": destination_ip,
        **parse_ping_output(output),
    }
