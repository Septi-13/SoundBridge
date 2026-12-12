"""Pembuat pesan palsu dengan format PERSIS seperti MQTT_FORMAT.md.

Dipakai fake_publisher.py (kirim ke broker/serial) dan mode Simulasi dashboard.
Semua pesan tetap lewat protocol.parse(), jadi kalau format berubah, simulator ikut ketahuan.
"""
import json
import random
from datetime import datetime, timedelta

from protocol import LABELS, topic

DARURAT = {"teriakan_alarm", "gedoran_darurat"}
# background_noise tidak dikirim Node 1 (lihat pseudocode proposal), jadi bobotnya 0
WEIGHTS = [0.90, 0.05, 0.05, 0.0]  # urutan = LABELS


# level suara tipikal (dBFS) per kelas, untuk bacaan sensor palsu
SOUND_DBFS = {"tamu": -26, "gedoran_darurat": -13, "teriakan_alarm": -12, "background_noise": -52}
VIB_RAW = {0: (80, 450), 1: (1400, 2300), 2: (3100, 4000)}


class FakeNode1:
    def __init__(self):
        self.boot = f"{random.getrandbits(32):08x}"  # = esp_random() saat boot
        self.seq = 0
        self.active = None  # (label, vib, confidence, berlaku_sampai) untuk bacaan sensor

    def sensor(self, now: datetime | None = None) -> tuple[str, str]:
        """Bacaan mentah tiap 1 dtk: level suara, getar, dan prediksi jendela saat ini."""
        now = now or datetime.now()
        if self.active and now <= self.active[3]:
            label, vib, conf = self.active[:3]
            dbfs = SOUND_DBFS[label] + random.uniform(-3, 3)
        else:
            label, vib, conf = "background_noise", 0, round(random.uniform(0.80, 0.97), 2)
            dbfs = SOUND_DBFS[label] + random.uniform(-5, 5) + (12 if random.random() < 0.1 else 0)  # TV
        d = {"v": 1, "sound_dbfs": round(dbfs, 1), "vibration_raw": random.randint(*VIB_RAW[vib]),
             "vibration_level": vib, "label": label, "confidence": conf}
        return topic("node1", "sensor"), json.dumps(d)

    def event(self, ts: datetime | None = None, label: str | None = None) -> tuple[str, str, dict]:
        self.seq += 1
        label = label or random.choices(LABELS, WEIGHTS)[0]
        if label == "tamu":
            vib = random.choices([1, 0], [0.6, 0.4])[0]  # bel tidak menggetarkan pintu
        elif label == "gedoran_darurat":
            vib = random.choices([2, 1], [0.85, 0.15])[0]  # gedoran hampir selalu terasa kuat di pintu
        else:
            vib = 0
        status = ("filtered" if label == "tamu" and vib == 0 and random.random() < 0.35  # suara TV/HP
                  else "escalating" if label in DARURAT else "notified")
        d = {"v": 1, "id": f"{self.boot}-{self.seq}", "label": label,
             "confidence": round(random.uniform(0.72, 0.99), 2), "vibration_level": vib,
             "status": status, "latency_ms": random.randint(90, 420)}
        if ts:
            d["ts"] = ts.isoformat(timespec="seconds")
        self.active = (label, vib, d["confidence"], (ts or datetime.now()) + timedelta(seconds=3))
        return topic("node1", "event"), json.dumps(d), d


def action_for(ev: dict) -> tuple[str, str, float] | None:
    """(topik, payload, jeda_detik) balasan/konfirmasi, atau None kalau tidak direspons."""
    if ev["status"] == "filtered":
        return None
    if ev["label"] in DARURAT:
        act, delay = "ack", random.uniform(3, 25)
    else:
        if random.random() < 0.15:
            return None
        act, delay = random.choice(["reply_1", "reply_2"]), random.uniform(2, 15)
    return topic("node1", "action"), json.dumps({"v": 1, "ref": ev["id"], "action": act}), delay


def heartbeat(node: str) -> tuple[str, str]:
    return topic(node, "heartbeat"), json.dumps(
        {"v": 1, "rssi": random.randint(-75, -45), "uptime_s": random.randint(60, 90000),
         "free_heap": random.randint(150000, 210000)})


def status(node: str, online: bool) -> tuple[str, str]:
    return topic(node, "status"), json.dumps({"online": online})


def history(days: int = 7):
    """Riwayat beberapa hari: list (waktu_terima, topik, payload), urut waktu."""
    now = datetime.now().replace(microsecond=0)
    n1, msgs = FakeNode1(), []
    for d in range(days, -1, -1):
        day = (now - timedelta(days=d)).replace(hour=0, minute=0, second=0)
        for _ in range(random.randint(10, 22)):
            hour = random.choices(range(24), [1] * 7 + [3] * 3 + [6] * 8 + [4] * 4 + [1] * 2)[0]
            ts = day + timedelta(hours=hour, minutes=random.randint(0, 59), seconds=random.randint(0, 59))
            if ts > now:
                continue
            t, p, ev = n1.event()
            msgs.append((ts, t, p))
            act = action_for(ev)
            if act:
                msgs.append((ts + timedelta(seconds=act[2]), act[0], act[1]))
    msgs.sort(key=lambda m: m[0])
    return [m for m in msgs if m[0] <= now]
