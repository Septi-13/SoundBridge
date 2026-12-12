"""Pengganti ESP32 1 (node1, sensor) dan ESP32 2 (node2, output) untuk tes tanpa hardware.

    python fake_publisher.py                       # kirim ke broker localhost, 1 kejadian / 3 dtk
    python fake_publisher.py --host 192.168.1.10 --interval 1 --count 50
    python fake_publisher.py --chaos               # sisipkan pesan rusak & duplikat (uji validasi)
    python fake_publisher.py --serial | python serial_receiver.py --stdin   # jalur Serial

Perilaku yang ditiru: status online (retained) + LWT offline, heartbeat tiap 10 dtk,
sensor tiap 1 dtk + fitur tiap 1,5 dtk dari node1, hasil klasifikasi (event) dari node2.
"""
import argparse
import json
import random
import sys
import threading
import time

import simulator as sim

BAD = [  # (topik, payload) yang harus DITOLAK penerima
    ("soundbridge/node2/event", '{"v":1,"id":"x-1","label":"kucing","confidence":0.9,"vibration_level":0,"status":"notified"}'),
    ("soundbridge/node2/event", '{"v":1,"id":"x-2","label":"bel_panggilan","confidence":1.7,"vibration_level":0,"status":"notified"}'),
    ("soundbridge/node2/event", '{"v":1,"id":"x-3","label":"bel_panggilan","confidence":0.8}'),
    ("soundbridge/node2/event", "{bukan json"),
    ("soundbridge/node1/features", '{"v":1,"id":"f-1","sound_rms":-3}'),
    ("soundbridge/node2/action", '{"v":1,"ref":"x-9","action":"reply_9"}'),
    ("soundbridge/node1/eventz", '{"v":1}'),
]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--interval", type=float, default=3.0, help="detik antar kejadian")
    p.add_argument("--count", type=int, default=0, help="jumlah kejadian (0 = terus)")
    p.add_argument("--chaos", action="store_true", help="sisipkan pesan rusak & duplikat")
    p.add_argument("--serial", action="store_true", help="tulis format Serial ke stdout, bukan MQTT")
    p.add_argument("--speed", type=float, default=1.0, help="pengali kecepatan jeda tombol")
    a = p.parse_args(argv)

    lock = threading.Lock()
    if a.serial:
        def send(t, payload, retain=False):
            with lock:
                print(f"{t} {payload}", flush=True)
    else:
        import paho.mqtt.client as mqtt
        clients = {}
        for node in ("node1", "node2"):  # dua koneksi terpisah, seperti dua ESP32
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"fake-{node}")
            c.will_set(*sim.status(node, False), qos=1, retain=True)
            c.connect(a.host, a.port, keepalive=15)
            c.loop_start()
            clients[node] = c

        def send(t, payload, retain=False):
            node = t.split("/")[1]
            clients.get(node, clients["node1"]).publish(t, payload, qos=1, retain=retain).wait_for_publish(5)
            if not t.endswith(("/sensor", "/features")):
                print(">>", t, payload, flush=True)

    for node in ("node1", "node2"):
        send(*sim.status(node, True), retain=True)
        send(*sim.heartbeat(node))

    stop = threading.Event()

    def heartbeats():
        while not stop.wait(10):
            for node in ("node1", "node2"):
                send(*sim.heartbeat(node))
    threading.Thread(target=heartbeats, daemon=True).start()

    n1, timers, i = sim.FakeNode1(), [], 0

    def sensors():  # bacaan sensor mentah tiap 1 dtk, seperti Node 1
        while not stop.wait(1):
            send(*n1.sensor())
    threading.Thread(target=sensors, daemon=True).start()

    def features():  # 8 fitur tiap 1,5 dtk dari ESP32 1
        while not stop.wait(1.5):
            send(*n1.features())
    threading.Thread(target=features, daemon=True).start()
    try:
        while a.count == 0 or i < a.count:
            t, payload, ev = n1.event()
            send(t, payload)
            if a.chaos and random.random() < 0.2:
                send(t, payload)  # duplikat (seperti QoS 1 kirim ulang)
            if a.chaos and random.random() < 0.25:
                send(*random.choice(BAD))
            act = sim.action_for(ev)
            if act:
                tm = threading.Timer(act[2] / a.speed, send, args=(act[0], act[1]))
                tm.start(); timers.append(tm)
            i += 1
            time.sleep(a.interval)
        for tm in timers:
            tm.join()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for tm in timers:
            tm.cancel()
        if not a.serial:
            for node, c in clients.items():
                send(*sim.status(node, False), retain=True)
                c.disconnect(); c.loop_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
