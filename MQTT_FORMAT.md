# Format pesan SoundBridge Home+ (protokol v1)

Dokumen ini kontrak antara firmware ESP32 (Node Pintu, satu-satunya node) dan dashboard. Kalau ada yang mau
diubah, ubah di sini dulu, lalu di `protocol.py` (validator) dan di firmware.

- Broker: Mosquitto di laptop, jaringan lokal, port 1883, tanpa internet.
- Semua payload berupa JSON UTF-8, maksimal 512 byte. Set `mqtt.setBufferSize(512)` di ESP32.
- Kirim dengan QoS 1 kalau bisa. PubSubClient hanya bisa publish QoS 0, dan itu tidak masalah
  karena penerima tetap aman dari pesan dobel.
- Isinya hanya metadata. Audio tidak pernah dikirim.
- Nama node diambil dari topik. Sistem memakai satu node saja, yaitu Node Pintu dengan nama `node1`.

## Ringkasan topik

| Topik | Pengirim | Isi | Retained |
|---|---|---|---|
| `soundbridge/node1/event` | Node Pintu | Kejadian suara hasil inference + sensor fusion | tidak |
| `soundbridge/<pengirim>/action` | Node Pintu atau pengirim lain | Balasan 1/2 atau konfirmasi darurat (opsional) | tidak |
| `soundbridge/node1/sensor` | Node Pintu | Bacaan sensor mentah + prediksi jendela saat ini, tiap 1 detik | tidak |
| `soundbridge/<node>/heartbeat` | semua node | Tanda hidup, tiap 10 detik | tidak |
| `soundbridge/<node>/status` | semua node + broker (LWT) | `{"online":true}` saat konek, `{"online":false}` otomatis dari broker saat node mati | **ya** |

Node Pintu subscribe ke `soundbridge/+/action` (untuk memutar DFPlayer). Dashboard subscribe ke `soundbridge/#`.

## 1. `soundbridge/node1/event`

```json
{"v":1,"id":"3fa2c1d0-12","label":"tamu","confidence":0.91,"vibration_level":1,"status":"notified","latency_ms":180}
```

| Field | Tipe | Wajib | Aturan |
|---|---|---|---|
| `v` | int | disarankan | Versi protokol, sekarang `1` |
| `id` | teks ≤40 | **ya** | Unik per kejadian. Format: `<bootId hex 8 digit>-<nomor urut>`. `bootId = esp_random()` saat boot supaya id tidak bentrok setelah ESP32 restart. |
| `label` | teks | **ya** | Salah satu dari `tamu`, `gedoran_darurat`, `teriakan_alarm`, `background_noise`. **Berubah 2026-12-12:** `ketukan_normal` dan `bel_panggilan` digabung menjadi `tamu`. Model dari tim ML perlu memakai kelas yang sama. |
| `confidence` | angka 0..1 | **ya** | Skor model untuk `label` (bukan persen) |
| `vibration_level` | int 0..2 | **ya** | SW-420: 0 tidak ada, 1 ringan, 2 kuat |
| `status` | teks | **ya** | `notified` = diteruskan ke pengguna; `filtered` = suara tamu tanpa getar pintu yang dianggap suara TV/HP, tidak mengganggu pengguna; `escalating` = darurat, menunggu konfirmasi |
| `latency_ms` | int | tidak | Waktu dari mulai rekam sampai publish. Dipakai untuk tabel uji latensi. |
| `ts` | teks ISO-8601 | tidak | Hanya kalau jam ESP32 sudah sinkron NTP, mis. `2026-12-11T15:42:07+07:00`. Kalau tidak, jangan dikirim. Dashboard selalu mencatat waktu terima sendiri. |

Aturan dari proposal (bagian 7):
- `background_noise` **tidak perlu dikirim**.
- Suara tamu tanpa getar yang dianggap suara TV/HP **tetap dikirim** dengan `status:"filtered"`, supaya dashboard bisa menghitung
  alarm palsu yang berhasil disaring (Skenario Uji 1).
- `gedoran_darurat` dan `teriakan_alarm` adalah kelas darurat: dikirim dengan `status:"escalating"` (threshold 70%).

## 2. `soundbridge/<pengirim>/action` (opsional)

```json
{"v":1,"ref":"3fa2c1d0-12","action":"reply_2"}
```

| Field | Wajib | Aturan |
|---|---|---|
| `ref` | **ya** | `id` kejadian yang dijawab (salin dari pesan event). |
| `action` | **ya** | `reply_1` (DFPlayer: "Sebentar, saya keluar"), `reply_2` ("Taruh paket di teras"), `ack` (hentikan eskalasi) |
| `ts`, `v` | tidak | Sama seperti di event |

Dashboard menghitung **waktu respons** = waktu terima action − waktu terima event.

## 3. `soundbridge/node1/sensor` — data sensor real-time

Guideline SIC mewajibkan dashboard **menampilkan data sensor real-time**, bukan hanya kejadian yang
sudah diklasifikasi. Node Pintu mengirim bacaan ini tiap 1 detik, termasuk saat hasilnya `background_noise`.

```json
{"v":1,"sound_dbfs":-42.5,"vibration_raw":310,"vibration_level":0,"label":"background_noise","confidence":0.91}
```

| Field | Wajib | Aturan |
|---|---|---|
| `sound_dbfs` | **ya** | Level suara jendela terakhir dari INMP441, `20*log10(RMS/32768)`, rentang -120..0 |
| `vibration_level` | **ya** | 0/1/2, sama seperti di event |
| `vibration_raw` | tidak | Nilai ADC SW-420 (pin AO → GPIO35), 0..4095 |
| `label`, `confidence` | tidak | Prediksi model untuk jendela 1,5 detik terakhir (boleh `background_noise`) |

Ini **bukan** audio. Isinya cuma satu angka level suara per detik, jadi tetap sesuai prinsip privasi
di proposal. Dashboard menyimpan data ini selama 24 jam terakhir saja.

## 4. `soundbridge/<node>/heartbeat`

```json
{"v":1,"rssi":-58,"uptime_s":3600,"free_heap":182000,"ip":"192.168.1.21"}
```

Semua field opsional. Kirim tiap 10 detik. Dashboard menganggap node offline kalau tidak ada
pesan selama 30 detik, atau kalau broker mengirim LWT `{"online":false}`.

## 5. `soundbridge/<node>/status` (LWT)

Saat `mqtt.connect(...)`, daftarkan *last will*: topik `soundbridge/<node>/status`, payload
`{"online":false}`, retained, QoS 1. Begitu konek, publish `{"online":true}` retained.
Contohnya ada di `firmware_contoh/`.

## Jalur cadangan: Serial USB (tanpa Wi-Fi/MQTT)

ESP32 menulis pesan yang **sama persis**, satu pesan per baris, dengan topik di depan:

```
soundbridge/node1/event {"v":1,"id":"3fa2c1d0-12","label":"tamu","confidence":0.91,"vibration_level":0,"status":"notified"}
```

Baris yang tidak diawali `soundbridge/` dianggap print debug dan diabaikan. Laptop menjalankan
`python serial_receiver.py --port COM5`.

## Pesan yang ditolak

Pesan yang melanggar aturan di atas tidak membuat penerima crash. Pesan itu dicatat di tabel
`rejected` beserta alasannya, dan tampil di sidebar dashboard ("Pesan ditolak"). Jadi saat
integrasi, kalau ada yang tidak muncul di dashboard, cek di situ dulu.

## Contoh kode ESP32

`firmware_contoh/node1_pintu_mqtt/` memakai PubSubClient +
ArduinoJson v7. Fungsi yang perlu dipanggil dari kode inference cuma satu:

```cpp
publishEvent("tamu", 0.87, vibLevel, "notified", latencyMs);
```

Keduanya sudah dicek compile untuk ESP32 Dev Module (core esp32 2.0.9, ArduinoJson 7.2.1,
PubSubClient 2.8), tapi belum dijalankan di board asli. Dengan `DEMO_MODE 1`, Node Pintu mengirim
kejadian palsu tiap 15 detik, jadi koneksi ke dashboard bisa dites dengan ESP32 polos.

## Format `model_metadata.json` (dari tim ML untuk tab Metrik Model)

Dashboard memakai file `model_metadata.json` dari notebook tim ML apa adanya:
`best_model`, `dataset_source`, `total_samples`, `feature_columns`, `classes`, dan `all_models`
(daftar `{model, train_acc, test_acc, macro_f1, overfit_gap}`). Kalau `dataset_source` mengandung
kata `dummy`, dashboard menandai modelnya sebagai hasil dataset dummy.

Opsional per model di `all_models` (kalau ada, bagian ini otomatis muncul di dashboard):
`precision`, `recall` (macro), `per_class` (`{kelas: {precision, recall, f1}}`), dan
`confusion_matrix` (5×5, urutan = `classes`, baris = label sebenarnya, kolom = prediksi).

`classes` harus sama persis dengan nilai `label` di topik event/sensor di atas. File `.pkl`
model tidak dibaca dashboard karena inferensi berjalan di ESP32.
