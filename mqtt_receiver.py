"""Penerima MQTT -> SQLite. Jalankan terpisah dari dashboard (terminal sendiri):

    python mqtt_receiver.py --host 192.168.1.10
    python mqtt_receiver.py --host localhost --db soundbridge.db -v

Tangguh: reconnect otomatis kalau broker mati/Wi-Fi putus, pesan rusak dicatat
ke tabel `rejected` (tidak bikin crash), duplikat QoS 1 diabaikan.
"""
import argparse
import logging
import signal
import sys

import paho.mqtt.client as mqtt

import db
import ingest

log = logging.getLogger("soundbridge.mqtt")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="localhost", help="alamat broker MQTT")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--user"), p.add_argument("--password")
    p.add_argument("--db", default=str(db.DB_PATH), help="file SQLite (default soundbridge.db)")
    p.add_argument("-v", "--verbose", action="store_true", help="tampilkan heartbeat juga")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("paho").setLevel(logging.WARNING)

    con = db.connect(a.db)
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="soundbridge-dashboard",
                    clean_session=False)  # broker menyimpan pesan QoS1 selama penerima mati sebentar
    if a.user:
        c.username_pw_set(a.user, a.password)
    c.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Ditolak broker: %s", reason_code)
            return
        log.info("Terhubung ke %s:%s, subscribe soundbridge/#", a.host, a.port)
        client.subscribe("soundbridge/#", qos=1)  # subscribe ulang setiap reconnect

    def on_disconnect(client, userdata, flags, reason_code, properties):
        log.warning("Putus dari broker (%s). Mencoba lagi otomatis...", reason_code)

    def on_message(client, userdata, msg):
        ingest.handle(con, msg.topic, msg.payload, source="mqtt")

    c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
    signal.signal(signal.SIGTERM, lambda *_: c.disconnect())

    while True:  # koneksi pertama juga dicoba ulang (mis. broker belum dinyalakan)
        try:
            c.connect(a.host, a.port, keepalive=30)
            break
        except OSError as e:
            log.warning("Broker %s:%s belum bisa dihubungi (%s). Coba lagi 3 detik.", a.host, a.port, e)
            try:
                import time; time.sleep(3)
            except KeyboardInterrupt:
                return 0
    try:
        c.loop_forever(retry_first_connection=True)
    except KeyboardInterrupt:
        log.info("Berhenti.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
