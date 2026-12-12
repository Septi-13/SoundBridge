"""Penerima lewat Serial USB (cadangan kalau MQTT/Wi-Fi tidak dipakai).

ESP32 menulis satu pesan per baris:  <topik> <json>
    soundbridge/node1/event {"v":1,"id":"3fa2c1d0-12","label":"tamu",...}
Baris lain (print debug biasa) diabaikan, jadi Serial.println debug tetap boleh.

    python serial_receiver.py --port COM5            # Windows
    python serial_receiver.py --port /dev/ttyUSB0    # Linux
    python fake_publisher.py --serial | python serial_receiver.py --stdin   # tes tanpa hardware
"""
import argparse
import logging
import sys
import time

import db
import ingest

log = logging.getLogger("soundbridge.serial")


def handle_line(con, line: str) -> bool | None:
    line = line.strip()
    if not line.startswith("soundbridge/"):
        if line:
            log.debug("debug ESP32: %s", line)
        return None
    topic, _, payload = line.partition(" ")
    return ingest.handle(con, topic, payload.strip(), source="serial")


def run_serial(con, port, baud):
    import serial  # pyserial
    while True:
        try:
            with serial.Serial(port, baud, timeout=1) as s:
                log.info("Membaca %s @ %d", port, baud)
                while True:
                    raw = s.readline()
                    if raw:
                        handle_line(con, raw.decode("utf-8", "replace"))
        except serial.SerialException as e:  # kabel dicabut / port dipakai Serial Monitor
            log.warning("Port %s tidak bisa dibaca (%s). Coba lagi 3 detik.", port, e)
            time.sleep(3)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--port", help="port serial ESP32")
    g.add_argument("--stdin", action="store_true", help="baca baris dari stdin (untuk tes)")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--db", default=str(db.DB_PATH))
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    con = db.connect(a.db)
    try:
        if a.stdin:
            for line in sys.stdin:
                handle_line(con, line)
        else:
            run_serial(con, a.port, a.baud)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
