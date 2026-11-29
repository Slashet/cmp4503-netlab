def validate_topology(topology):
    if not isinstance(topology, dict):
        raise ValueError("Topoloji bir JSON nesnesi olmalı.")

    devices = set()

    for field in ("switches", "hosts"):
        names = topology.get(field)

        if not isinstance(names,list):
            raise ValueError(f"'{field}' alanı bir liste olmalı.")

        for name in names:
            if not isinstance(name, str) or not name.strip():
                raise ValueError(f"'{field}' içinde boş veya geçersiz cihaz adı var.")
        
            if name in devices:
                raise ValueError(f"'{name}' cihaz adı birden fazla kez kullanılmış.")

            devices.add(name)

    links = topology.get("links", [])
    if not isinstance(links, list):
        raise ValueError("'links' alanı bir liste olmalı.")

    used_ports = set()

    for number, link in enumerate(links, start=1):
        if not isinstance(link, dict):
            raise ValueError(f"{number}. bağlantı bir JSON nesnesi olamlı.")

        for side in ("left", "right"):
            device = link.get(side)
            port = link.get(f"{side}_port")

            if not isinstance(device, str) or device not in devices:
                raise ValueError(
                    f"{number}. bağlantının '{side}' ucunda",
                    f"tanımsız cihaz var: {device!r}."
                )

            if type(port) is not int or port < 0:
                raise ValueError(
                    f"{number}. bağlantıda '{device}' için port numarası",
                    "sıfır veya daha büyük bir tam sayı olmalı"
                )

            endpoint = (device, port)

            if endpoint in used_ports:
                raise ValueError(
                    f"{number}. bağlantıda '{device}-eth{port}' zaten kullanılıyor."
                )

            used_ports.add(endpoint)