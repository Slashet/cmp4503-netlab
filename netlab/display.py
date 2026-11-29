



def show_topology(topology):
    switches = topology["switches"]
    hosts = topology["hosts"]
    links = topology.get("links", [])

    print("Switchler:", ", ".join(switches))
    print("Hostlar:", ", ".join(hosts))
    print(f"Bağlantılar ({len(links)}):")

    for link in links:
        left_interface = f"{link['left']}-eth{link['left_port']}"
        right_interface = f"{link['right']}-eth{link['right_port']}"
        print(f"{left_interface} <-> {right_interface}")