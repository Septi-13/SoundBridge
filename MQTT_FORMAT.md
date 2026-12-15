# Kontrak MQTT SoundBridge Home+ (protokol v1, arsitektur 6.0)

Kontrak antara **ESP32 1 (Sensor Node)**, **ESP32 2 (Output Node)**, dan **dashboard** di laptop.
Kalau ada yang mau diubah, ubah di dokumen ini dulu, lalu di `protocol.py` (validator dashboard)
dan di firmware.

**Diperbarui 2026-12-12** mengikuti diagram 6.0: ESP32 1 mengirim fitur, ESP32 2 menjalankan
Random Forest dan mengirim hasilnya (`node2/event`).

## Aturan umum

- Broker: Mosquitto di laptop, port 1883, Wi-Fi lokal, tanpa internet.
- Payload JSON UTF-8, **maksimal 512 byte** (`mqtt.setBufferSize(512)` di kedua ESP32).
- QoS 0 (PubSubClient) boleh. Pesan dobel aman karena dashboard membuang `id` yang sama.
- Isinya hanya angka dan hasil klasifikasi. **Audio tidak pernah dikirim.**
- Nama node diambil dari topik: `node1` = ESP32 1 (Sensor), `node2` = ESP32 2 (Output).
- Field `v` = versi protokol, sekarang `1`. Disarankan selalu dikirim.
- Field `ts` (waktu ESP32, ISO-8601) opsional, hanya kalau jam sudah sinkron NTP. Dashboard
  selalu mencatat waktu terima sendiri.

## Ringkasan topik

| Topik | Pengirim | Penerima | Interval | Retained |
|---|---|---|---|---|
| `soundbridge/node1/features` | ESP32 1 | **ESP32 2**, dashboard | 1,5 dtk | tidak |
| `soundbridge/node1/sensor` | ESP32 1 | dashboard | 1 dtk | tidak |
| `soundbridge/node2/event` | ESP32 2 | dashboard | saat ada kejadian | tidak |
| `soundbridge/node1/heartbeat`, `soundbridge/node2/heartbeat` | masing-masing | dashboard | 10 dtk | tidak |
| `soundbridge/node1/status`, `soundbridge/node2/status` | masing-masing + broker (LWT) | dashboard | saat konek/putus | **ya** |
| `soundbridge/node2/action` | ESP32 2 (push button konfirmasi) | dashboard | saat tombol ditekan | tidak |

Subscribe:
- ESP32 2: `soundbridge/node1/features`.
- Dashboard: `soundbridge/#`.

```
ESP32 1 ──features (1,5 dtk)──▶ broker ──▶ ESP32 2 ──Random Forest + fusion──▶ OLED
   │                                                  │
   ├─sensor (1 dtk)──▶ broker ──▶ dashboard ◀──────────┘ node2/event
   └─heartbeat/status                     ◀── heartbeat/status ESP32 2
```

## 1. `soundbridge/node1/features` (ESP32 1 → ESP32 2)

Delapan fitur dari jendela audio 1,5 detik (24.000 sampel @16 kHz) dan sensor getar.

```json
{"v":1,"id":"3fa2c1d0-f128","sound_rms":0.2134,"sound_peak":0.7412,"sound_std":0.2011,"crest_factor":3.473,"peak_count":6,"duration_high":0.42,"vib_active":1,"vib_pulse_count":3}
```

| Field | Tipe | Wajib | Aturan |
|---|---|---|---|
| `id` | teks ≤40 | **ya** | Unik per jendela: `<bootId hex 8 digit>-f<nomor urut>`. `bootId = esp_random()` saat boot. |
| `sound_rms` | angka ≥0 | **ya** | |
| `sound_peak` | angka ≥0 | **ya** | |
| `sound_std` | angka ≥0 | **ya** | |
| `crest_factor` | angka ≥0 | **ya** | `sound_peak / sound_rms` |
| `peak_count` | int ≥0 | **ya** | |
| `duration_high` | angka ≥0 | **ya** | |
| `vib_active` | int 0/1 | **ya** | SW-420 DO aktif di jendela ini |
| `vib_pulse_count` | int ≥0 | **ya** | Jumlah pulsa DO di jendela ini |

**Penting untuk tim ML dan firmware:** cara hitung dan **satuan** tiap fitur harus sama persis
dengan kolom di dataset yang dipakai melatih Random Forest (urutan `feature_columns` di
`model_metadata.json`). Misalnya kalau di dataset `sound_rms` dinormalisasi 0..1 (dibagi 32768),
di ESP32 juga harus begitu. Kalau beda, model akan salah tebak walau akurasinya bagus di laptop.

Dashboard menyimpan fitur ini (tabel `features`, bisa diekspor CSV). Data ini bisa dipakai
sebagai **dataset asli** untuk melatih ulang model.

## 2. `soundbridge/node1/sensor` (ESP32 1 → dashboard)

Untuk grafik sensor waktu nyata di dashboard (syarat guideline).

```json
{"v":1,"sound_dbfs":-42.5,"vibration_level":0}
```

| Field | Wajib | Aturan |
|---|---|---|
| `sound_dbfs` | **ya** | Level suara 1 detik terakhir, `20*log10(RMS/32768)`, rentang -120..0 |
| `vibration_level` | **ya** | 0 = tidak ada getar, 1 = ada getar (SW-420 DO). Nilai 2 (getar kuat) boleh kalau dihitung dari `vib_pulse_count`. |
| `vibration_raw` | tidak | Nilai ADC 0..4095, hanya kalau memakai pin AO |
| `label`, `confidence` | tidak | Biasanya tidak ada di ESP32 1 (ESP32 1 tidak menjalankan model) |

## 3. `soundbridge/node2/event` (ESP32 2 → dashboard)

Hasil Random Forest + sensor fusion. Dikirim saat ada kejadian (tidak perlu untuk `background_noise`).

```json
{"v":1,"id":"9b01e2aa-57","src":"3fa2c1d0-f128","label":"bel_panggilan","confidence":0.91,"vibration_level":0,"status":"notified","latency_ms":180}
```

| Field | Tipe | Wajib | Aturan |
|---|---|---|---|
| `id` | teks ≤40 | **ya** | Unik per kejadian: `<bootId ESP32 2>-<nomor urut>` |
| `label` | teks | **ya** | Salah satu dari 8 kelas model (sama dengan `classes` di `model_metadata.json`): `ketukan_normal`, `bel_panggilan`, `gedoran_darurat`, `teriakan_alarm`, `suara_anjing`, `suara_orang`, `klakson_kendaraan`, `background_noise`. `tamu` juga diterima. |
| `confidence` | angka 0..1 | **ya** | Probabilitas kelas pemenang dari Random Forest (bukan persen) |
| `vibration_level` | int 0..2 | **ya** | Dari `vib_active` / `vib_pulse_count` jendela yang diklasifikasi |
| `status` | teks | **ya** | `notified` = diteruskan ke pengguna; `filtered` = ketukan tanpa getar (kemungkinan suara TV/HP), tidak mengganggu pengguna; `escalating` = darurat |
| `src` | teks | **wajib untuk pelabelan** | `id` pesan `features` yang diklasifikasi, supaya kejadian bisa dilacak ke fiturnya |
| `latency_ms` | int | tidak | Dari jendela selesai direkam sampai event dikirim |

Aturan fusion (dari proposal):
- `ketukan_normal` dianggap tamu asli kalau ada getar (`vibration_level ≥ 1`). Tanpa getar
  **tetap dikirim** dengan `status:"filtered"`, supaya dashboard bisa menghitung alarm palsu yang tersaring.
- `bel_panggilan` tidak wajib disertai getar.
- `gedoran_darurat` dan `teriakan_alarm` = darurat, `status:"escalating"`, ambang keyakinan 75%.
  Tamu (`ketukan_normal`, `bel_panggilan`) ambang 70%; info suara sekitar ambang 45%.
- `suara_anjing`, `suara_orang`, `klakson_kendaraan` = **info suara sekitar**: `status:"notified"`,
  tanpa getar. Dashboard menampilkannya di tabel dan notifikasi kecil saja.
- `background_noise` tidak perlu dikirim.
- Dashboard menampilkan `ketukan_normal` dan `bel_panggilan` sebagai **"Tamu"**.

## 4. `soundbridge/<node>/heartbeat` (kedua ESP32)

```json
{"v":1,"rssi":-58,"uptime_s":3600,"free_heap":182000,"ip":"192.168.1.21"}
```

Semua field opsional. Kirim tiap 10 detik. Dashboard menganggap node terputus kalau tidak ada
pesan apa pun selama 30 detik, atau kalau broker mengirim LWT `{"online":false}`.

## 5. `soundbridge/<node>/status` (kedua ESP32, LWT)

Saat `mqtt.connect(...)`, daftarkan *last will*: topik `soundbridge/<node>/status`, payload
`{"online":false}`, retained. Begitu tersambung, publish `{"online":true}` retained.

## 6. `soundbridge/node2/action` (push button konfirmasi di ESP32 2)

Penghuni menekan push button di ESP32 2 untuk menyatakan "saya sudah melihat peringatan darurat".

```json
{"v":1,"ref":"9b01e2aa-57","action":"ack"}
```

- `ref` = `id` **event darurat terakhir** (status `escalating`) yang dikirim ESP32 2. Tamu tidak perlu dikonfirmasi.
- Satu `ack` mengonfirmasi darurat yang dirujuk **dan semua darurat sebelumnya** yang masih aktif.
- Dashboard mengubah statusnya jadi Dikonfirmasi, kotak darurat hilang, dan waktu respons
  (waktu terima `ack` − waktu terima event) tercatat.
- Kirim hanya saat ada darurat aktif. Beri debounce sekitar 200 ms supaya satu tekanan tidak terkirim berkali-kali.
- Contoh wiring: push button antara GPIO4 dan GND, `pinMode(4, INPUT_PULLUP)`, tertekan = `LOW`.
- Nilai `action` lain yang diterima dashboard: `reply_1`, `reply_2` (cadangan untuk balasan tamu).

## Contoh kode (PubSubClient + ArduinoJson v7)

Koneksi dengan LWT, dipakai di kedua ESP32 (ganti `NODE_ID`):

```cpp
#define NODE_ID "node1"   // ESP32 2: "node2"
const char* T_STATUS = "soundbridge/" NODE_ID "/status";
mqtt.setBufferSize(512);
if (mqtt.connect("soundbridge-" NODE_ID, nullptr, nullptr, T_STATUS, 1, true, "{\"online\":false}")) {
  mqtt.publish(T_STATUS, "{\"online\":true}", true);
  // ESP32 2: mqtt.subscribe("soundbridge/node1/features");
}
```

ESP32 1, kirim fitur:

```cpp
void publishFeatures(float rms, float peak, float stdv, int peakCount, float durHigh, int vibActive, int vibPulses) {
  JsonDocument d;
  char id[24]; snprintf(id, sizeof id, "%08lx-f%lu", (unsigned long)bootId, (unsigned long)++featSeq);
  d["v"] = 1; d["id"] = id;
  d["sound_rms"] = rms; d["sound_peak"] = peak; d["sound_std"] = stdv;
  d["crest_factor"] = rms > 0 ? peak / rms : 0;
  d["peak_count"] = peakCount; d["duration_high"] = durHigh;
  d["vib_active"] = vibActive; d["vib_pulse_count"] = vibPulses;
  char buf[512]; size_t n = serializeJson(d, buf);
  mqtt.publish("soundbridge/node1/features", (uint8_t*)buf, n);
}
```

ESP32 2, kirim hasil klasifikasi:

```cpp
void publishEvent(const char* label, float conf, int vib, const char* status, const char* srcId, uint32_t latencyMs) {
  JsonDocument d;
  char id[24]; snprintf(id, sizeof id, "%08lx-%lu", (unsigned long)bootId, (unsigned long)++eventSeq);
  d["v"] = 1; d["id"] = id; d["src"] = srcId;
  d["label"] = label; d["confidence"] = conf; d["vibration_level"] = vib;
  d["status"] = status; d["latency_ms"] = latencyMs;
  char buf[512]; size_t n = serializeJson(d, buf);
  mqtt.publish("soundbridge/node2/event", (uint8_t*)buf, n);
}
```

Heartbeat (kedua ESP32, tiap 10 dtk): `{"v":1,"rssi":WiFi.RSSI(),"uptime_s":millis()/1000,"free_heap":ESP.getFreeHeap()}`
ke `soundbridge/<node>/heartbeat`.

## Mengetes tanpa ESP32

```bash
mosquitto -c mosquitto.conf -v
python mqtt_receiver.py --host localhost
python fake_publisher.py --chaos      # pura-pura jadi ESP32 1 dan ESP32 2
```

Lihat isi pesan yang lewat: `mosquitto_sub -h <ip-laptop> -t "soundbridge/#" -v`.
Kirim satu pesan uji: `mosquitto_pub -h <ip-laptop> -t soundbridge/node2/event -m "{\"v\":1,\"id\":\"t-1\",\"label\":\"bel_panggilan\",\"confidence\":0.9,\"vibration_level\":0,\"status\":\"notified\"}"`

## Jalur cadangan: Serial USB

ESP32 menulis pesan yang sama, satu per baris, dengan topik di depan, lalu laptop menjalankan
`python serial_receiver.py --port COM5`:

```
soundbridge/node2/event {"v":1,"id":"9b01e2aa-57","label":"bel_panggilan","confidence":0.91,"vibration_level":0,"status":"notified"}
```

Baris yang tidak diawali `soundbridge/` dianggap print debug dan diabaikan.

## Pesan yang ditolak

Pesan yang melanggar aturan di atas tidak membuat penerima berhenti. Pesan itu dicatat beserta
alasannya dan tampil di sidebar dashboard admin ("Pesan ditolak"). Saat integrasi, kalau ada yang
tidak muncul di dashboard, cek di situ dulu.

## Format `model_metadata.json` (tim ML → tab Metrik Model)

`best_model`, `dataset_source`, `total_samples`, `feature_columns`, `classes`, dan `all_models`
(daftar `{model, train_acc, test_acc, macro_f1, overfit_gap}`). Opsional per model: `precision`,
`recall`, `per_class` (`{kelas: {precision, recall, f1}}`), `confusion_matrix` (urutan = `classes`).
`classes` harus sama dengan nilai `label` di `node2/event`. File `.pkl` tidak dibaca dashboard.
