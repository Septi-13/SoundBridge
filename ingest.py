"""Satu pintu masuk pesan: validasi -> simpan. Dipakai MQTT, Serial, dan simulator."""
import logging
from datetime import datetime

import db
import protocol

log = logging.getLogger("soundbridge.ingest")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def handle(con, topic: str, payload, source: str = "mqtt", rx_ts: str | None = None) -> bool:
    """Proses satu pesan. True kalau diterima. Tidak pernah melempar error."""
    ts = rx_ts or now_iso()
    try:
        node, kind, data = protocol.parse(topic, payload)
    except protocol.InvalidMessage as e:
        log.warning("DITOLAK %s: %s | %r", topic, e, payload[:120] if payload else payload)
        db.log_rejected(con, source, topic, payload, str(e), ts)
        return False
    if kind == "event":
        data["label_raw"] = data["label"]  # label asli model, dipakai untuk pelabelan / akurasi lapangan
    if data.get("label") in db.OLD_LABELS:  # ketukan_normal / bel_panggilan ditampilkan sebagai "tamu"
        data["label"] = db.OLD_LABELS[data["label"]]
    try:
        if kind == "features":
            new = db.insert_features(con, node, data, ts)
            log.debug("%s fitur %s%s", node, data["id"], "" if new else " (duplikat)")
        elif kind == "event":
            new = db.insert_event(con, node, data, ts)
            log.info("%s %s %s %.0f%% getar=%s %s", node, data["id"], data["label"],
                     data["confidence"] * 100, data["vibration_level"],
                     data["status"] if new else "(duplikat, diabaikan)")
        elif kind == "action":
            ok = db.insert_action(con, node, data, ts)
            log.info("%s aksi %s -> %s%s", node, data["action"], data["ref"],
                     "" if ok else " (kejadian belum ada, disimpan dulu)")
        elif kind == "sensor":
            db.insert_sensor(con, node, data, ts)
            log.debug("%s sensor %.1f dBFS getar=%s %s", node, data["sound_dbfs"],
                      data["vibration_level"], data.get("label") or "")
        elif kind == "heartbeat":
            db.update_heartbeat(con, node, data, ts)
            log.debug("%s heartbeat rssi=%s", node, data.get("rssi"))
        else:
            db.update_status(con, node, data["online"], ts)
            log.info("%s %s", node, "ONLINE" if data["online"] else "OFFLINE")
        return True
    except Exception as e:  # error database dsb: catat, jangan matikan penerima
        log.exception("Gagal menyimpan pesan %s", topic)
        db.log_rejected(con, source, topic, payload, f"error simpan: {e}", ts)
        return False
