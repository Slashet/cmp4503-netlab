import json
import os
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path


HISTORY = "ai-history.jsonl"
FOUNDRY_KEYS = tuple("NETLAB_FOUNDRY_" + name for name in ("ENDPOINT", "DEPLOYMENT", "API_KEY", "TOKEN"))
STATUS = {"healthy": "Sağlıklı", "fault_found": "Arıza bulundu", "inconclusive": "Kesin sonuç alınamadı"}
FAULT = {"link_failure": "Bağlantı kopması", "packet_loss": "Paket kaybı", "high_delay": "Yüksek gecikme"}
REMEDY = {"link_up": "linkinin iki ucu açıldı", "netem_removed": "linkindeki kayıp/gecikme kuralı kaldırıldı"}


def user_settings():
    if any(os.environ.get(key) for key in FOUNDRY_KEYS):
        return None  # Foundry uses the caller's environment.
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = base / "cmp4503-netlab" / "foundry.env"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    settings = {}
    for line in lines:
        key, separator, raw = line.strip().removeprefix("export ").partition("=")
        key = key.strip()
        if separator and key in FOUNDRY_KEYS:
            values = shlex.split(raw, comments=True)
            if len(values) > 1:
                raise ValueError(f"{path} dosyasında {key} tek bir değer içermeli.")
            settings[key] = values[0] if values else ""
    return settings


def saved_dir():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "cmp4503-netlab"


def save_result(source, destination, origin, result, *paths):
    record = {"source": source, "destination": destination, "at": time.time(), "origin": origin,
              "result": {key: result.get(key) for key in ("diagnosis", "model", "deployment", "error", "remedy")}}
    for path in paths:
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
        except OSError as error:
            print(f"Teşhis kaydedilemedi ({path}): {error}", file=sys.stderr, flush=True)
    return record


def read_lines(path):
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    except OSError as error:
        print(f"Teşhis kaydı okunamadı ({path}): {error}", file=sys.stderr)
        return []
    records = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError:
            print(f"{path} içinde bozuk bir kayıt atlandı.", file=sys.stderr)
    return records


def manual_result(source, destination, result):
    return save_result(source, destination, "Elle başlatılan teşhis", result, saved_dir() / HISTORY)


def all_results(status_path):
    # latest-ai.json holds the single result saved by versions without a history.
    paths = (saved_dir() / "latest-ai.json", saved_dir() / HISTORY, status_path.with_name(HISTORY))
    records = sorted((record for path in paths for record in read_lines(path)), key=lambda record: record["at"])
    if not status_path.exists():
        print("Monitör çalışmıyor. Otomatik teşhisler şu anda gösterilemiyor.", file=sys.stderr)
        return records
    try:
        agent = json.loads(status_path.read_text(encoding="utf-8")).get("agent_state")
    except (OSError, ValueError):
        return records
    if agent == "unconfigured":
        print("Uyarı: monitörde Foundry ayarı yok, otomatik teşhis kapalı.", file=sys.stderr)
    elif agent == "running":
        print("Monitör şu anda bir olayı inceliyor.", file=sys.stderr)
    return records


def show_result(record):
    result = record["result"]
    date = datetime.fromtimestamp(record["at"]).strftime("%d.%m.%Y %H:%M:%S")
    print(f"{record['source']} → {record['destination']}  |  {record['origin']}  |  {date}")
    if result.get("model") or result.get("deployment"):
        print("Model:", result.get("model") or result["deployment"])
    if result.get("error"):
        print("Teşhis tamamlanamadı:", result["error"])
        return
    diagnosis = result["diagnosis"]
    print("Sonuç:", STATUS[diagnosis["status"]])
    if diagnosis["fault_type"] in FAULT:
        print("Arıza türü:", FAULT[diagnosis["fault_type"]])
    if diagnosis.get("suspected_location"):
        print("Şüpheli konum:", ", ".join(diagnosis["suspected_location"]))
    print(diagnosis["explanation"])
    if diagnosis.get("next_check"):
        print("Sonraki kontrol:", diagnosis["next_check"])
    remedy = result.get("remedy")
    if remedy and remedy["applied"]:
        check = remedy["verification"]
        outcome = "sorun giderildi" if remedy["resolved"] else "sorun sürüyor"
        print(f"Otomatik çözüm: {remedy['link']} {REMEDY[remedy['action']]}. "
              f"Doğrulama: {check['received']}/{check['sent']} ping yanıtlandı, {outcome}.")
    elif remedy:
        print("Otomatik çözüm uygulanmadı:", remedy["reason"])
