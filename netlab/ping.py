import re


PACKET_SUMMARY = re.compile(
    r"(?P<sent>\d+) packets transmitted,\s*"
    r"(?P<received>\d+) (?:packets )?received\b"
)

RTT_SUMMARY = re.compile(
    r"rtt min/avg/max/mdev = "
    r"[\d.]+/(?P<average>[\d.]+)/[\d.]+/[\d.]+ ms"
)


def parse_ping_output(output):
    packets = PACKET_SUMMARY.search(output)
    if packets is None:
        raise ValueError("Ping çıktısında gönderilen ve alınan paket sayıları bulunamadı.")

    sent = int(packets["sent"])
    received = int(packets["received"])

    if sent == 0 or received > sent:
        raise ValueError(f"Geçersiz ping sayımları: gönderilen={sent}, alınan={received}")

    average_rtt_ms = None

    if received > 0:
        rtt = RTT_SUMMARY.search(output)
        if rtt is None:
            raise ValueError("Ping yanıtı var ancak ortalama RTT okunamadı.")
        average_rtt_ms = float(rtt["average"])

    return {
        "sent": sent,
        "received": received,
        "loss_percent": round(100 * (sent - received) / sent, 2),
        "average_rtt_ms": average_rtt_ms,
    }