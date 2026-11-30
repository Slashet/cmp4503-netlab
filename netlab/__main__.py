import argparse
import json
import os
import sys
from pathlib import Path

from .display import show_topology
from .live import fetch_live_topology, request_admin
from .validation import validate_topology


def load_topology(path):
    with path.open(encoding="utf-8-sig") as file:
        topology = json.load(file)

    validate_topology(topology)
    return topology


def main():
    parser = argparse.ArgumentParser(
        prog="netlab",
        description="Mininet laboratuvarını yönetir.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("show", help="Topoloji haritasını gösterir.")
    show.add_argument("--file", type=Path, help="Topolojiyi JSON dosyasından oku.")

    switch = commands.add_parser("switch", help="Switch yönetimi.")
    switch_commands = switch.add_subparsers(dest="switch_command", required=True)
    add_switch = switch_commands.add_parser("add", help="Çalışan ağa switch ekler.")
    add_switch.add_argument("name")

    host = commands.add_parser("host", help="Host yönetimi.")
    host_commands = host.add_subparsers(dest="host_command", required=True)
    add_host = host_commands.add_parser("add", help="Yeni host oluşturup switch'e bağlar.")
    add_host.add_argument("name")
    add_host.add_argument("--switch", required=True, dest="switch_name")

    link = commands.add_parser("link", help="Bağlantı yönetimi.")
    link_commands = link.add_subparsers(dest="link_command", required=True)
    add_link = link_commands.add_parser("add", help="İki switch arasında link kurar.")
    add_link.add_argument("left", help="Birinci switch.")
    add_link.add_argument("right", help="İkinci switch.")

    ping = commands.add_parser("ping", help="İki lab hostu arasında ping ölçer.")
    ping.add_argument("source")
    ping.add_argument("destination")
    ping.add_argument("--count", type=int, choices=range(1, 11), default=3)

    run = commands.add_parser("run", help="Mininet terminalini açar.")
    serve = commands.add_parser("serve", help="Mininet ağını arka planda çalıştırır.")

    for command in (run, serve):
        command.add_argument("--file", type=Path, required=True)

    args = parser.parse_args()

    if args.command in ("switch", "link", "host", "ping"):
        if sys.platform != "linux":
            parser.exit(1, "Canlı ağ yönetimi için Ubuntu'da çalıştır.\n")

        if args.command == "switch":
            request = {"action": "switch.add", "name": args.name}
        elif args.command == "host":
            request = {"action": "host.add", "name": args.name, "switch": args.switch_name}
        elif args.command == "link":
            request = {"action": "link.add", "left": args.left, "right": args.right}
        else:
            request = {
                "action": "ping",
                "source": args.source,
                "destination": args.destination,
                "count": args.count,
            }

        try:
            result = request_admin(request)
            print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
        except PermissionError:
            parser.exit(1, "Bu yönetim işlemi için sudo kullan.\n")
        except (FileNotFoundError, ConnectionRefusedError):
            parser.exit(1, "Yönetim kanalına ulaşılamadı. Lab servisini kontrol et.\n")
        except (OSError, ValueError) as error:
            parser.exit(1, f"Yönetim işlemi: {error}\n")
        return

    if args.command == "show" and args.file is None:
        if sys.platform != "linux":
            parser.exit(1, "Canlı sorgu için Ubuntu'yu veya --file seçeneğini kullan.\n")

        try:
            show_topology(fetch_live_topology())
        except (FileNotFoundError, ConnectionRefusedError):
            parser.exit(1, "Lab servisine ulaşılamadı.\n")
        except (OSError, ValueError) as error:
            parser.exit(1, f"Canlı topoloji okunamadı: {error}\n")
        return

    try:
        topology = load_topology(args.file)
    except OSError as error:
        parser.exit(1, f"Dosya okunamadı: {error}\n")
    except UnicodeDecodeError:
        parser.exit(1, "Dosya okunamadı: UTF-8 kodlaması bekleniyor.\n")
    except json.JSONDecodeError as error:
        parser.exit(1, f"Geçersiz JSON: satır {error.lineno}, sütun {error.colno}.\n")
    except ValueError as error:
        parser.exit(1, f"Topoloji hatası: {error}\n")

    if args.command == "show":
        show_topology(topology)
        return

    if sys.platform != "linux":
        parser.exit(1, "Mininet ağını başlatmak için Ubuntu'da çalıştır.\n")
    if os.geteuid() != 0:
        parser.exit(1, "Mininet ağını başlatmak için sudo kullan.\n")

    from .runtime import run_lab

    try:
        run_lab(topology, topology_path=args.file, background=(args.command == "serve"))
    except ModuleNotFoundError as error:
        if error.name == "mininet":
            parser.exit(1, "Bu Python ortamında Mininet kurulu değil.\n")
        raise
    except ValueError as error:
        parser.exit(1, f"Topoloji hatası: {error}\n")


if __name__ == "__main__":
    main()
