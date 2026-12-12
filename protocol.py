"""Kontrak pesan SoundBridge Home+ (protokol v1, arsitektur 6.0: 2 ESP32). Lihat MQTT_FORMAT.md.

Satu-satunya tempat aturan validasi. Dipakai penerima MQTT, penerima Serial,
simulator, dan tes, jadi semuanya pasti memakai format yang sama.
"""
import json
import re
from datetime import datetime

PROTOCOL_VERSION = 1
TOPIC_ROOT = "soundbridge"
TOPIC_RE = re.compile(r"^soundbridge/([a-z0-9_-]{1,24})/(event|action|heartbeat|status|sensor|features)$")

# Kelas keluaran Random Forest di ESP32 2 (= classes di model_metadata.json tim ML)
MODEL_LABELS = ("ketukan_normal", "gedoran_darurat", "teriakan_alarm", "bel_panggilan", "background_noise",
                "suara_anjing", "suara_orang", "klakson_kendaraan")
INFO_LABELS = ("suara_anjing", "suara_orang", "klakson_kendaraan")  # info suara sekitar: bukan tamu, bukan darurat
# "tamu" juga diterima. Dashboard menampilkan ketukan_normal + bel_panggilan sebagai "Tamu".
LABELS = MODEL_LABELS + ("tamu",)
FEATURES_FLOAT = ("sound_rms", "sound_peak", "sound_std", "crest_factor", "duration_high")
FEATURES_INT = {"peak_count": (0, 100000), "vib_active": (0, 1), "vib_pulse_count": (0, 100000)}
EVENT_STATUS = ("notified", "filtered", "escalating")
ACTIONS = ("reply_1", "reply_2", "ack")
MAX_PAYLOAD = 512  # byte; samakan dengan mqtt.setBufferSize() di ESP32


class InvalidMessage(ValueError):
    pass


def _int(d, key, lo=None, hi=None, required=False):
    if key not in d or d[key] is None:
        if required:
            raise InvalidMessage(f"'{key}' wajib ada")
        return None
    v = d[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        raise InvalidMessage(f"'{key}' harus bilangan bulat, dapat {v!r}")
    v = int(v)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise InvalidMessage(f"'{key}'={v} di luar rentang {lo}..{hi}")
    return v


def _str(d, key, choices=None, maxlen=40, required=True):
    v = d.get(key)
    if v is None:
        if required:
            raise InvalidMessage(f"'{key}' wajib ada")
        return None
    if not isinstance(v, str) or not v or len(v) > maxlen:
        raise InvalidMessage(f"'{key}' harus teks 1..{maxlen} karakter")
    if choices and v not in choices:
        raise InvalidMessage(f"'{key}'={v!r} tidak dikenal (pilihan: {', '.join(choices)})")
    return v


def _ts(d):
    """ts dari perangkat opsional (ESP32 belum tentu punya jam NTP)."""
    v = d.get("ts")
    if v in (None, ""):
        return None
    try:
        return datetime.fromisoformat(str(v)).isoformat(timespec="seconds")
    except ValueError:
        raise InvalidMessage(f"'ts' bukan ISO-8601: {v!r}")


def parse(topic: str, payload: bytes | str) -> tuple[str, str, dict]:
    """Kembalikan (node, jenis, data_bersih) atau lempar InvalidMessage."""
    m = TOPIC_RE.match(topic)
    if not m:
        raise InvalidMessage(f"topik tidak dikenal: {topic}")
    node, kind = m.groups()
    raw = payload.encode() if isinstance(payload, str) else payload
    if len(raw) > MAX_PAYLOAD:
        raise InvalidMessage(f"payload {len(raw)} byte > {MAX_PAYLOAD}")
    try:
        d = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InvalidMessage(f"bukan JSON: {e}")
    if not isinstance(d, dict):
        raise InvalidMessage("payload harus objek JSON")
    v = _int(d, "v", 1, 99)
    if v is not None and v > PROTOCOL_VERSION:
        raise InvalidMessage(f"versi protokol {v} belum didukung")

    if kind == "event":
        conf = d.get("confidence")
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
            raise InvalidMessage("'confidence' harus angka 0..1")
        out = {
            "id": _str(d, "id"),
            "label": _str(d, "label", LABELS),
            "confidence": round(float(conf), 4),
            "vibration_level": _int(d, "vibration_level", 0, 2, required=True),
            "status": _str(d, "status", EVENT_STATUS),
            "latency_ms": _int(d, "latency_ms", 0, 60000),
            "src": _str(d, "src", required=False),
            "ts_device": _ts(d),
        }
    elif kind == "features":
        out = {"id": _str(d, "id")}
        for k in FEATURES_FLOAT:
            x = d.get(k)
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x < 1e9:
                raise InvalidMessage(f"'{k}' harus angka >= 0")
            out[k] = float(x)
        for k, (lo, hi) in FEATURES_INT.items():
            out[k] = _int(d, k, lo, hi, required=True)
    elif kind == "action":
        out = {"ref": _str(d, "ref"), "action": _str(d, "action", ACTIONS), "ts_device": _ts(d)}
    elif kind == "heartbeat":
        out = {"rssi": _int(d, "rssi", -127, 0), "uptime_s": _int(d, "uptime_s", 0),
               "free_heap": _int(d, "free_heap", 0), "ip": _str(d, "ip", maxlen=45, required=False)}
    elif kind == "sensor":
        db_ = d.get("sound_dbfs")
        if isinstance(db_, bool) or not isinstance(db_, (int, float)) or not -120 <= db_ <= 0:
            raise InvalidMessage("'sound_dbfs' harus angka -120..0")
        conf = d.get("confidence")
        if conf is not None and (isinstance(conf, bool) or not isinstance(conf, (int, float))
                                 or not 0 <= conf <= 1):
            raise InvalidMessage("'confidence' harus angka 0..1")
        out = {"sound_dbfs": round(float(db_), 1),
               "vibration_raw": _int(d, "vibration_raw", 0, 4095),
               "vibration_level": _int(d, "vibration_level", 0, 2, required=True),
               "label": _str(d, "label", LABELS, required=False),
               "confidence": None if conf is None else round(float(conf), 4)}
    else:  # status (LWT, retained)
        if not isinstance(d.get("online"), bool):
            raise InvalidMessage("'online' harus true/false")
        out = {"online": d["online"]}
    return node, kind, out


def topic(node: str, kind: str) -> str:
    return f"{TOPIC_ROOT}/{node}/{kind}"
