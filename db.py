"""Penyimpanan log kejadian SoundBridge Home+ (SQLite) + ekspor CSV.

Penerima (MQTT/Serial) menulis, dashboard membaca. Mode WAL dipakai supaya
keduanya bisa jalan bersamaan tanpa "database is locked".
"""
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
DB_PATH = HERE / "soundbridge.db"        # data asli dari hardware
SIM_DB_PATH = HERE / "soundbridge_sim.db"  # data simulasi dashboard

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        TEXT NOT NULL,      -- 'id' dari Node 1, mis. '3fa2c1d0-128'
    node            TEXT NOT NULL,      -- dari topik, mis. 'node1'
    ts              TEXT NOT NULL,      -- waktu diterima laptop (ISO, jam lokal) -> acuan grafik
    ts_device       TEXT,               -- waktu dari ESP32 kalau ada (NTP)
    label           TEXT NOT NULL,
    confidence      REAL NOT NULL,
    vibration_level INTEGER NOT NULL,   -- 0 tidak ada, 1 ringan, 2 kuat
    status          TEXT NOT NULL,      -- notified | filtered | escalating | acknowledged | replied
    action          TEXT,               -- reply_1 | reply_2 | ack
    response_s      REAL,               -- detik dari kejadian sampai tombol ditekan
    latency_ms      INTEGER,
    UNIQUE (node, event_id)             -- QoS 1 bisa kirim dobel -> diabaikan
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS features (   -- 8 fitur dari ESP32 1 tiap 1,5 dtk (bisa jadi data latih asli)
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    node            TEXT NOT NULL,
    feat_id         TEXT NOT NULL,
    ts              TEXT NOT NULL,
    sound_rms REAL, sound_peak REAL, sound_std REAL, crest_factor REAL,
    peak_count INTEGER, duration_high REAL, vib_active INTEGER, vib_pulse_count INTEGER,
    UNIQUE (node, feat_id)
);
CREATE INDEX IF NOT EXISTS idx_features_ts ON features(ts);

CREATE TABLE IF NOT EXISTS labeled_feedback (  -- label manual admin untuk melatih ulang model (feedback loop)
    id              TEXT PRIMARY KEY,   -- = features.feat_id (id pesan soundbridge/node1/features)
    sound_rms REAL, sound_peak REAL, sound_std REAL, crest_factor REAL,
    peak_count INTEGER, duration_high REAL, vib_active INTEGER, vib_pulse_count INTEGER,
    predicted_label TEXT,               -- tebakan ESP32 2 (kosong kalau ESP32 2 tidak mengirim event)
    label           TEXT NOT NULL,      -- label sebenarnya dari admin
    labeled_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actions (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    node      TEXT NOT NULL,
    ts        TEXT NOT NULL,
    ts_device TEXT,
    ref       TEXT NOT NULL,            -- event_id yang dijawab
    action    TEXT NOT NULL,
    matched   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS nodes (
    node      TEXT PRIMARY KEY,
    last_seen TEXT,
    online    INTEGER,                  -- dari pesan status (LWT); NULL = belum pernah lapor
    rssi      INTEGER,
    uptime_s  INTEGER,
    free_heap INTEGER,
    ip        TEXT
);

CREATE TABLE IF NOT EXISTS sensor (     -- bacaan mentah tiap ~1 dtk, disimpan 24 jam terakhir
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    node            TEXT NOT NULL,
    ts              TEXT NOT NULL,
    sound_dbfs      REAL NOT NULL,      -- level suara INMP441 (dBFS, 0 = maksimum)
    vibration_raw   INTEGER,            -- ADC SW-420 (0..4095)
    vibration_level INTEGER NOT NULL,   -- 0/1/2
    label           TEXT,               -- prediksi jendela 1,5 dtk ini (termasuk background_noise)
    confidence      REAL
);
CREATE INDEX IF NOT EXISTS idx_sensor_ts ON sensor(ts);

CREATE TABLE IF NOT EXISTS llm_log (    -- riwayat tanya-jawab asisten (bukti untuk laporan)
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    mode     TEXT NOT NULL,              -- ringkasan | jelaskan | tanya
    question TEXT,
    answer   TEXT NOT NULL,
    engine   TEXT NOT NULL               -- nama model Gemini atau 'lokal'
);

CREATE TABLE IF NOT EXISTS rejected (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    source  TEXT,                       -- mqtt | serial
    topic   TEXT,
    payload TEXT,
    reason  TEXT
);
"""

ACK_STATUS = {"ack": "acknowledged", "reply_1": "replied", "reply_2": "replied"}


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path, check_same_thread=False, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(events)")}
    for col in ("src", "label_raw"):  # database lama: tambah kolom tanpa menghapus data
        if col not in cols:
            con.execute(f"ALTER TABLE events ADD COLUMN {col} TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS idx_events_src ON events(src)")
    con.commit()
    migrate_labels(con)
    return con


# Nama kelas lama (sebelum disamakan dengan model tim ML) -> nama baru
OLD_LABELS = {"teriakan_darurat": "teriakan_alarm", "alarm_sirene": "teriakan_alarm",
              "ketukan_normal": "tamu", "bel_panggilan": "tamu"}


def migrate_labels(con: sqlite3.Connection) -> None:
    """Ubah label lama di database yang sudah ada supaya dashboard tidak error."""
    for table in ("events", "sensor"):
        for old, new in OLD_LABELS.items():
            con.execute(f"UPDATE {table} SET label=? WHERE label=?", (new, old))
    con.commit()


def _touch_node(con, node, ts):
    con.execute("INSERT INTO nodes(node, last_seen) VALUES(?,?) "
                "ON CONFLICT(node) DO UPDATE SET last_seen=excluded.last_seen", (node, ts))


def _match(con, action_row_id, node_ref, ref, action, ts):
    ev = con.execute("SELECT id, ts FROM events WHERE event_id=? ORDER BY id DESC LIMIT 1",
                     (ref,)).fetchone()
    if not ev:
        return False
    resp = (pd.Timestamp(ts) - pd.Timestamp(ev[1])).total_seconds()
    con.execute("UPDATE events SET status=?, action=?, response_s=? WHERE id=?",
                (ACK_STATUS[action], action, round(max(resp, 0), 1), ev[0]))
    if action == "ack":  # satu tekanan tombol = semua darurat sebelumnya ikut dikonfirmasi
        con.execute("UPDATE events SET status='acknowledged', action='ack',"
                    " response_s=ROUND(MAX((julianday(?) - julianday(ts)) * 86400, 0), 1)"
                    " WHERE status='escalating' AND id < ?", (ts, ev[0]))
    con.execute("UPDATE actions SET matched=1 WHERE id=?", (action_row_id,))
    return True


def insert_event(con, node: str, ev: dict, ts: str) -> bool:
    """True kalau baru, False kalau duplikat."""
    cur = con.execute(
        "INSERT OR IGNORE INTO events (event_id, node, ts, ts_device, label, confidence,"
        " vibration_level, status, latency_ms, src, label_raw) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (ev["id"], node, ts, ev.get("ts_device"), ev["label"], ev["confidence"],
         ev["vibration_level"], ev["status"], ev.get("latency_ms"), ev.get("src"),
         ev.get("label_raw", ev["label"])))
    new = cur.rowcount == 1
    if new:  # aksi yang datang lebih dulu dari kejadiannya (jarang, tapi bisa)
        for aid, a, ats in con.execute("SELECT id, action, ts FROM actions WHERE ref=? AND matched=0",
                                       (ev["id"],)).fetchall():
            _match(con, aid, node, ev["id"], a, ats)
    _touch_node(con, node, ts)
    con.commit()
    return new


def insert_action(con, node: str, act: dict, ts: str) -> bool:
    """True kalau kejadian yang dirujuk ketemu."""
    cur = con.execute("INSERT INTO actions (node, ts, ts_device, ref, action) VALUES (?,?,?,?,?)",
                      (node, ts, act.get("ts_device"), act["ref"], act["action"]))
    ok = _match(con, cur.lastrowid, node, act["ref"], act["action"], ts)
    _touch_node(con, node, ts)
    con.commit()
    return ok


def update_heartbeat(con, node: str, hb: dict, ts: str):
    con.execute("INSERT INTO nodes(node, last_seen, online, rssi, uptime_s, free_heap, ip)"
                " VALUES(?,?,1,?,?,?,?) ON CONFLICT(node) DO UPDATE SET last_seen=excluded.last_seen,"
                " online=1, rssi=excluded.rssi, uptime_s=excluded.uptime_s,"
                " free_heap=excluded.free_heap, ip=COALESCE(excluded.ip, nodes.ip)",
                (node, ts, hb.get("rssi"), hb.get("uptime_s"), hb.get("free_heap"), hb.get("ip")))
    con.commit()


def update_status(con, node: str, online: bool, ts: str):
    con.execute("INSERT INTO nodes(node, last_seen, online) VALUES(?,?,?) ON CONFLICT(node)"
                " DO UPDATE SET online=excluded.online,"
                " last_seen=CASE WHEN excluded.online THEN excluded.last_seen ELSE nodes.last_seen END",
                (node, ts, int(online)))
    con.commit()


SENSOR_KEEP_HOURS = 24
_sensor_count = 0


FEATURE_COLS = ("sound_rms", "sound_peak", "sound_std", "crest_factor", "peak_count", "duration_high",
                "vib_active", "vib_pulse_count")


def insert_features(con, node: str, f: dict, ts: str) -> bool:
    cur = con.execute(f"INSERT OR IGNORE INTO features (node, feat_id, ts, {', '.join(FEATURE_COLS)})"
                      f" VALUES (?,?,?{',?' * len(FEATURE_COLS)})",
                      (node, f["id"], ts, *[f[k] for k in FEATURE_COLS]))
    _touch_node(con, node, ts)
    con.commit()
    return cur.rowcount == 1


def load_features(con, limit=500) -> pd.DataFrame:
    return _read(con, f"SELECT * FROM features ORDER BY id DESC LIMIT {int(limit)}")


def insert_sensor(con, node: str, s: dict, ts: str):
    global _sensor_count
    con.execute("INSERT INTO sensor (node, ts, sound_dbfs, vibration_raw, vibration_level, label, confidence)"
                " VALUES (?,?,?,?,?,?,?)", (node, ts, s["sound_dbfs"], s.get("vibration_raw"),
                                            s["vibration_level"], s.get("label"), s.get("confidence")))
    _touch_node(con, node, ts)
    _sensor_count += 1
    if _sensor_count % 300 == 0:  # buang data lama supaya file tidak membengkak
        cutoff = (pd.Timestamp(ts) - pd.Timedelta(hours=SENSOR_KEEP_HOURS)).isoformat()
        con.execute("DELETE FROM sensor WHERE ts < ?", (cutoff,))
    con.commit()


def log_llm(con, mode, question, answer, engine, ts):
    con.execute("INSERT INTO llm_log (ts, mode, question, answer, engine) VALUES (?,?,?,?,?)",
                (ts, mode, question, answer, engine))
    con.commit()


def load_llm_log(con, limit=20) -> pd.DataFrame:
    return _read(con, f"SELECT * FROM llm_log ORDER BY id DESC LIMIT {int(limit)}")


def log_rejected(con, source, topic, payload, reason, ts):
    if isinstance(payload, bytes):
        payload = payload[:600].decode("utf-8", "replace")
    con.execute("INSERT INTO rejected (ts, source, topic, payload, reason) VALUES (?,?,?,?,?)",
                (ts, source, topic, str(payload)[:600], reason))
    con.commit()


# ------------------------------------------------------------------ baca
def _read(con, sql, ts_cols=("ts",)):
    df = pd.read_sql(sql, con)
    for c in ts_cols:
        if c in df:
            df[c] = pd.to_datetime(df[c], format="ISO8601")
    return df


# ------------------------------------------------------------------ pelabelan (feedback loop)
FEEDBACK_CSV_COLS = list(FEATURE_COLS) + ["label"]  # urutan wajib untuk retrain_with_feedback.py


def load_features_for_labeling(con, limit=50, vib_only=False) -> pd.DataFrame:
    """Fitur terbaru ESP32 1 + tebakan ESP32 2 (events.src = features.feat_id) + label yang sudah disimpan."""
    where = "WHERE f.vib_active = 1" if vib_only else ""
    sql = (f"SELECT f.ts, f.feat_id AS id, {', '.join('f.' + c for c in FEATURE_COLS)},"
           " COALESCE(e.label_raw, e.label) AS predicted_label, e.confidence, lf.label AS saved_label"
           " FROM features f"
           " LEFT JOIN events e ON e.id = (SELECT MAX(id) FROM events WHERE src = f.feat_id)"
           " LEFT JOIN labeled_feedback lf ON lf.id = f.feat_id"
           f" {where} ORDER BY f.id DESC LIMIT {int(limit)}")
    return _read(con, sql)


def save_feedback(con, rows, ts: str) -> int:
    """rows: dict dengan id, 8 fitur, predicted_label, label. Label ulang menimpa yang lama."""
    n = 0
    for r in rows:
        con.execute(f"INSERT OR REPLACE INTO labeled_feedback (id, {', '.join(FEATURE_COLS)}, predicted_label,"
                    f" label, labeled_at) VALUES (?{', ?' * len(FEATURE_COLS)}, ?, ?, ?)",
                    (r["id"], *[r[c] for c in FEATURE_COLS], r.get("predicted_label") or None, r["label"], ts))
        n += 1
    con.commit()
    return n


def load_feedback(con) -> pd.DataFrame:
    return _read(con, "SELECT * FROM labeled_feedback ORDER BY labeled_at", ("labeled_at",))


def feedback_csv(con) -> str:
    return pd.read_sql(f"SELECT {', '.join(FEEDBACK_CSV_COLS)} FROM labeled_feedback ORDER BY labeled_at",
                       con).to_csv(index=False)


def load_events(con) -> pd.DataFrame:
    return _read(con, "SELECT * FROM events ORDER BY ts")


def load_sensor(con, seconds: int = 90) -> pd.DataFrame:
    """Bacaan sensor N detik terakhir (relatif ke bacaan terbaru)."""
    last = con.execute("SELECT MAX(ts) FROM sensor").fetchone()[0]
    if not last:
        return _read(con, "SELECT * FROM sensor WHERE 0")
    cutoff = (pd.Timestamp(last) - pd.Timedelta(seconds=seconds)).isoformat()
    return _read(con, f"SELECT * FROM sensor WHERE ts >= '{cutoff}' ORDER BY ts")


def load_nodes(con) -> pd.DataFrame:
    return _read(con, "SELECT * FROM nodes ORDER BY node", ("last_seen",))


def load_rejected(con, limit=50) -> pd.DataFrame:
    return _read(con, f"SELECT * FROM rejected ORDER BY id DESC LIMIT {int(limit)}")


def export_csv(con, out_dir: Path | str, since: str | None = None) -> list[Path]:
    """Tulis events.csv, actions.csv, sensor.csv, features.csv, llm_log.csv, rejected.csv, nodes.csv ke out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    where = " WHERE ts >= ?" if since else ""
    args = (since,) if since else ()
    files = []
    for table in ("events", "actions", "sensor", "features", "llm_log", "rejected"):
        p = out_dir / f"{table}.csv"
        pd.read_sql(f"SELECT * FROM {table}{where} ORDER BY id", con, params=args).to_csv(p, index=False)
        files.append(p)
    p = out_dir / "nodes.csv"
    pd.read_sql("SELECT * FROM nodes", con).to_csv(p, index=False)
    files.append(p)
    return files
