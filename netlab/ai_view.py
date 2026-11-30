import json
import os
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile


FOUNDRY_KEYS = tuple("NETLAB_FOUNDRY_" + name for name in ("ENDPOINT", "DEPLOYMENT", "API_KEY", "TOKEN"))
STATUS = {"healthy": "Sağlıklı", "fault_found": "Arıza bulundu", "inconclusive": "Kesin sonuç alınamadı"}
FAULT = {"link_failure": "Bağlantı kopması", "packet_loss": "Paket kaybı", "high_delay": "Yüksek gecikme"}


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


def saved_path():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "cmp4503-netlab" / "latest-ai.json"


def read_record(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        print(f"Teşhis kaydı okunamadı ({path}): {error}", file=sys.stderr)
        return {}


def manual_result(source, destination, result):
    record = {"source": source, "destination": destination, "at": time.time(), "origin": "Elle başlatılan teşhis",
              "result": {key: result.get(key) for key in ("diagnosis", "model", "deployment", "error")}}
    path = saved_path()
    temporary = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(record, stream, ensure_ascii=False)
        temporary.replace(path)
    except OSError as error:
        print(f"Teşhis kaydedilemedi: {error}", file=sys.stderr)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return record


def latest_result(status_path):
    saved = read_record(saved_path())
    monitor = read_record(status_path)
    events = [pair["event"] for pair in monitor.get("pairs", []) if pair.get("event")]
    events.extend(monitor.get("closed_events", []))
    records = [saved] if saved else []
    for event in events:
        if event.get("diagnosis"):
            records.append({"source": event["source"], "destination": event["destination"],
                            "at": event.get("diagnosed_at", event["opened_at"]), "origin": "Monitör olayı",
                            "result": event["diagnosis"]})
    if not records:
        print("Henüz kayıtlı AI teşhisi yok. Yeni bir teşhis için: netlab ai h1 h5")
        if monitor.get("agent_state") == "running":
            print("Monitör şu anda bir olayı inceliyor.")
        return None
    return max(records, key=lambda record: record["at"])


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
