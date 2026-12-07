import argparse
import json
import os
import sys
from pathlib import Path

from .agent import diagnose_with_foundry
from .ai_view import all_results, manual_result, show_result, user_settings
from .display import show_topology
from .faults import autofix_enabled, set_autofix
from .live import fetch_live_topology, request_admin, request_measure
from .monitor import STATUS_PATH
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
    switch_commands = switch.add_subparsers(dest="subcommand", required=True)
    add_switch = switch_commands.add_parser("add", help="Çalışan ağa switch ekler.")
    add_switch.add_argument("name")
    add_switch.set_defaults(action="switch.add")

    host = commands.add_parser("host", help="Host yönetimi.")
    host_commands = host.add_subparsers(dest="subcommand", required=True)
    add_host = host_commands.add_parser("add", help="Yeni host oluşturup switch'e bağlar.")
    add_host.add_argument("name")
    add_host.add_argument("--switch", required=True)
    add_host.set_defaults(action="host.add")
    for name, group in (("switch", switch_commands), ("host", host_commands)):
        remove = group.add_parser("remove", help="Cihazı canlı ve kalıcı topolojiden kaldırır.")
        remove.add_argument("name")
        remove.add_argument("--cascade", action="store_true", help="Cihaza bağlı linkleri de kaldır.")
        remove.set_defaults(action=f"{name}.remove")

    link = commands.add_parser("link", help="Bağlantı yönetimi.")
    link_commands = link.add_subparsers(dest="subcommand", required=True)
    add_link = link_commands.add_parser("add", help="Bir switch'e switch veya boşta host bağlar.")
    add_link.add_argument("left", help="Birinci cihaz.")
    add_link.add_argument("right", help="İkinci cihaz.")
    add_link.set_defaults(action="link.add")
    remove_link = link_commands.add_parser("remove", help="Bir linki uç arayüzleriyle kaldırır.")
    remove_link.add_argument("left", help="Birinci arayüz.")
    remove_link.add_argument("right", help="İkinci arayüz.")
    remove_link.set_defaults(action="link.remove")

    ping = commands.add_parser("ping", help="İki lab hostu arasında ping ölçer.")
    ping.add_argument("source")
    ping.add_argument("destination")
    ping.add_argument("--count", type=int, choices=range(1, 11), default=3)
    ping.set_defaults(action="ping")

    fault = commands.add_parser("fault", help="Lab linklerinde geçici arıza yönetimi.")
    fault_commands = fault.add_subparsers(dest="subcommand", required=True)
    apply_fault = fault_commands.add_parser("apply", help="Bir linkte arıza uygular.")
    clear_fault = fault_commands.add_parser("clear", help="Bir linkin arızasını geri alır.")
    for command in (apply_fault, clear_fault):
        command.add_argument("left", help="Birinci arayüz, örn. s1-eth3.")
        command.add_argument("right", help="İkinci arayüz, örn. s2-eth3.")
    apply_fault.add_argument("kind", choices=("loss", "delay", "down"))
    apply_fault.add_argument("value", type=float, nargs="?", help="Kayıp yüzdesi veya gecikme (ms).")
    apply_fault.add_argument("--direction", choices=("left", "right", "both"), default="both")
    apply_fault.add_argument("--duration", type=float, help="Otomatik geri alma süresi (s).")
    apply_fault.set_defaults(action="fault.apply")
    clear_fault.set_defaults(action="fault.clear")
    fault_commands.add_parser("show", help="Etkin arızaları gösterir.").set_defaults(action="fault.show")

    traffic = commands.add_parser("traffic", help="Sıra numaralı UDP akışlarını yönetir.")
    traffic_commands = traffic.add_subparsers(dest="subcommand", required=True)
    start = traffic_commands.add_parser("start", help="Bir UDP akışı başlatır.")
    start.add_argument("source")
    start.add_argument("destination")
    start.add_argument("--size", type=int, default=128, help="UDP yükü (bayt).")
    start.add_argument("--rate", type=float, default=20, help="Saniyedeki paket.")
    end = start.add_mutually_exclusive_group()
    end.add_argument("--count", type=int)
    end.add_argument("--duration", type=float, help="Akış süresi (s).")
    start.set_defaults(action="traffic.start")
    traffic_commands.add_parser("list", help="Akışları ve ölçümleri gösterir.").set_defaults(action="traffic.list")
    stop = traffic_commands.add_parser("stop", help="Bir UDP akışını durdurur.")
    stop.add_argument("id")
    stop.set_defaults(action="traffic.stop")

    commands.add_parser("inspect", help="Canlı port durumunu ve ölçümleri gösterir.")
    monitor = commands.add_parser("monitor", help="İzleyici durumunu gösterir.")
    monitor.add_subparsers(dest="subcommand", required=True).add_parser("status")
    diagnosis = commands.add_parser("diagnose", help="Foundry ile bir lab yolunu teşhis eder.")
    diagnosis.add_argument("source")
    diagnosis.add_argument("destination")
    ai = commands.add_parser("ai", help="Son AI teşhisini gösterir. 'logs' tüm eski teşhisleri listeler. "
                             "'auto on|off' otomatik çözümü açar veya kapatır. "
                             "İki host verilirse yeni teşhis çalıştırır.")
    ai.add_argument("source", nargs="?", help="Kaynak host (örn. h1), logs veya auto.")
    ai.add_argument("destination", nargs="?", help="Hedef host (örn. h5) veya auto için on/off.")

    experiment = commands.add_parser("experiment", help="Tekrarlı deney ve değerlendirme.")
    trials = experiment.add_subparsers(dest="subcommand", required=True)
    trial = trials.add_parser("run", help="Bir koşulu tekrarlı çalıştırıp operatör kaydına yazar.")
    trial.add_argument("source")
    trial.add_argument("destination")
    trial.add_argument("--kind", required=True, choices=("healthy", "loss", "delay", "down"))
    trial.add_argument("--link", nargs=2, metavar=("LEFT", "RIGHT"))
    trial.add_argument("--value", type=float)
    trial.add_argument("--direction", choices=("left", "right", "both"))
    trial.add_argument("--repeats", type=int, default=3)
    trial.add_argument("--measure-only", action="store_true", help="Yalnızca gerçek ağ ölçümlerini kaydet.")
    trials.add_parser("report", help="Teşhis doğruluğunu, süreyi ve yanlış alarm oranını gösterir.")

    run = commands.add_parser("run", help="Mininet terminalini açar.")
    serve = commands.add_parser("serve", help="Mininet ağını arka planda çalıştırır.")

    for command in (run, serve):
        command.add_argument("--file", type=Path, required=True)

    args = parser.parse_args()

    if args.command == "ai":
        if args.source == "auto":
            if args.destination not in (None, "on", "off"):
                ai.error("Kullanım: netlab ai auto [on|off]")
            if args.destination:
                if sys.platform != "linux" or os.geteuid() != 0:
                    parser.exit(1, "Otomatik çözümü değiştirmek için sudo kullan.\n")
                set_autofix(args.destination == "on")
            print("Otomatik çözüm:", "açık" if autofix_enabled() else "kapalı")
            return
        if args.source not in (None, "logs") and not args.destination:
            ai.error("Yeni teşhis için iki host ver. Örnek: netlab ai h1 h5")
        if not args.destination:
            records = all_results(STATUS_PATH)
            if not records:
                print("Henüz kayıtlı AI teşhisi yok. Yeni bir teşhis için: netlab ai h1 h5")
            for record in records if args.source == "logs" else records[-1:]:
                show_result(record)
                if args.source == "logs":
                    print()
            return
        if sys.platform != "linux":
            parser.exit(1, "Canlı teşhis için Ubuntu'da çalıştır.\n")
        try:
            if sys.stderr.isatty():
                print(f"{args.source} → {args.destination} için AI teşhisi çalışıyor…", file=sys.stderr)
            result = diagnose_with_foundry(args.source, args.destination, settings=user_settings())
        except (OSError, ValueError) as error:
            parser.exit(1, f"Teşhis başlatılamadı: {error}\n")
        show_result(manual_result(args.source, args.destination, result))
        return

    if args.command == "diagnose":
        if sys.platform != "linux":
            parser.exit(1, "Canlı teşhis için Ubuntu'da çalıştır.\n")
        try:
            result = diagnose_with_foundry(args.source, args.destination)
        except ValueError as error:
            parser.exit(1, f"Teşhis başlatılamadı: {error}\n")
        print(json.dumps(result, ensure_ascii=False))
        return

    if args.command == "experiment":
        if sys.platform != "linux" or os.geteuid() != 0:
            parser.exit(1, "Deney yönetimi için Ubuntu'da sudo kullan.\n")
        from .experiment import experiment_report, run_experiment

        try:
            result = run_experiment(args) if args.subcommand == "run" else experiment_report()
        except (OSError, ValueError) as error:
            parser.exit(1, f"Deney işlemi: {error}\n")
        print(json.dumps(result, ensure_ascii=False))
        return

    if args.command in ("inspect", "monitor"):
        if sys.platform != "linux":
            parser.exit(1, "Canlı sorgu için Ubuntu'da çalıştır.\n")
        try:
            if args.command == "inspect":
                result = request_measure({"action": "inspect"})
            else:
                result = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            parser.exit(1, f"Canlı durum okunamadı: {error}\n")
        print(json.dumps(result, ensure_ascii=False))
        return

    if hasattr(args, "action"):
        if sys.platform != "linux":
            parser.exit(1, "Canlı ağ yönetimi için Ubuntu'da çalıştır.\n")

        request = {key: value for key, value in vars(args).items()
                   if key not in ("command", "subcommand")}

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
