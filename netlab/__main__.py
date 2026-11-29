import argparse
import json
import os
import sys
from pathlib import Path

from .display import show_topology
from .live import fetch_live_topology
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
    show.add_argument(
        "--file",
        type=Path,
        help="Dosyadan oku. Verilmezse çalışan Linux servisine bağlan.",
    )

    run = commands.add_parser("run", help="Mininet terminalini açar.")
    serve = commands.add_parser("serve", help="Mininet ağını arka planda çalıştırır.")

    for command in (run, serve):
        command.add_argument(
            "--file",
            type=Path,
            required=True,
            help="Topolojinin JSON dosyası.",
        )

    args = parser.parse_args()

    if args.command == "show" and args.file is None:
        if sys.platform != "linux":
            parser.exit(1, "Canlı sorgu için Ubuntu'yu, dosyadan okumak için --file seçeneğini kullan.\n")

        try:
            topology = fetch_live_topology()
        except (FileNotFoundError, ConnectionRefusedError):
            parser.exit(1, "Lab servisine ulaşılamadı. systemctl status mininet-lab ile kontrol et.\n")
        except (OSError, ValueError) as error:
            parser.exit(1, f"Canlı topoloji okunamadı: {error}\n")

        show_topology(topology)
        return

    try:
        topology = load_topology(args.file)
    except OSError as error:
        parser.exit(1, f"Dosya okunamadı: {error}\n")
    except UnicodeDecodeError:
        parser.exit(1, "Dosya okunamadı: UTF-8 kodlaması bekleniyor.\n")
    except json.JSONDecodeError as error:
        parser.exit(
            1,
            f"Geçersiz JSON: {error.lineno}. satır, "
            f"{error.colno}. sütun: {error.msg}\n",
        )
    except ValueError as error:
        parser.exit(1, f"Topoloji hatası: {error}\n")

    if args.command == "show":
        show_topology(topology)
        return

    if sys.platform != "linux":
        parser.exit(1, "Mininet ağını başlatmak için Ubuntu'da çalıştır.\n")

    if os.geteuid() != 0:
        parser.exit(1, "Mininet ağını başlatmak için komutu sudo ile çalıştır.\n")

    from .runtime import run_lab

    try:
        run_lab(topology, background=(args.command == "serve"))
    except ModuleNotFoundError as error:
        if error.name == "mininet":
            parser.exit(1, "Bu Python ortamında Mininet kurulu değil.\n")
        raise
    except ValueError as error:
        parser.exit(1, f"Topoloji hatası: {error}\n")


if __name__ == "__main__":
    main()