from ipaddress import IPv4Interface, IPv4Network


LAB_NETWORK = IPv4Network("10.0.0.0/8")


def next_host_address(existing_addresses):
    used = set()

    for address in existing_addresses:
        ip = IPv4Interface(address).ip
        used.add(ip)

    for candidate in LAB_NETWORK.hosts():
        if candidate not in used:
            return f"{candidate}/{LAB_NETWORK.prefixlen}"

    raise ValueError("Laboratuvar ağında kullanılabilir IPv4 adresi kalmadı.")