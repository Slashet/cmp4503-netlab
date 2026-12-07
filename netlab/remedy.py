from .faults import REMEDIES
from .live import request_measure


def target_link(diagnosis):
    if diagnosis.get("status") != "fault_found" or diagnosis.get("fault_type") not in REMEDIES:
        return None
    sites = diagnosis.get("suspected_location") or []
    if len(sites) == 1 and sites[0].count(" <-> ") == 1:
        return tuple(sites[0].split(" <-> "))
    if len(sites) == 2 and not any(" <-> " in site for site in sites):
        return tuple(sites)
    return None


def apply_remedy(source, destination, result, measure=request_measure):
    diagnosis = result.get("diagnosis") or {}
    link = target_link(diagnosis)
    if link is None:
        return {"applied": False, "reason": "Teşhis tek bir arızalı linki göstermiyor."}
    label = " <-> ".join(link)
    try:
        action = measure({"action": "remedy", "fault_type": diagnosis["fault_type"],
                          "left": link[0], "right": link[1]})
        check = measure({"action": "ping", "source": source, "destination": destination, "count": 5})
    except (ValueError, OSError) as error:
        return {"applied": False, "link": label, "reason": str(error)}
    rtt = check.get("average_rtt_ms")
    # shortcut: fixed 20 ms matches the monitor's default delay threshold, not a tuned value.
    resolved = check["received"] == check["sent"] and rtt is not None and rtt < 20
    return {"applied": True, "link": label, "action": action["action"], "resolved": resolved,
            "verification": {key: check.get(key) for key in ("sent", "received", "average_rtt_ms")}}
