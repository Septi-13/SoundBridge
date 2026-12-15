# SoundBridge Home+ — backend & dashboard

## Mulai cepat (tanpa hardware)

Jalankan perintah dari dalam folder ini, supaya `.streamlit/config.toml` (font) ikut terbaca.

```bash
pip install -r requirements.txt
python -m pytest -q tests            # 42 tes validasi, penyimpanan & asisten
streamlit run app.py                 # masuk sebagai admin, mode "Simulasi" di sidebar
```

## Login

Ada dua peran. **Admin** melihat tab Pemantauan, Riwayat, dan Metrik Model, serta memilih sumber data
(Simulasi atau MQTT/Serial). **User** (penghuni) hanya melihat Pemantauan dan Riwayat.
Akun diatur di `.streamlit/secrets.toml` bagian `[users]` (contoh di `secrets.toml.example`).
Kalau bagian itu belum ada, dipakai akun demo `admin` / `admin123` dan `penghuni` / `penghuni123`.
Ganti sebelum demo, dan jangan cantumkan kata sandi di laporan.

## Notifikasi dan getar di HP

Setiap kejadian baru (selain yang disaring) memunculkan peringatan di layar dan membuat HP bergetar
(pola panjang untuk darurat). Tekan **Aktifkan notifikasi & getar** di sidebar sekali setelah masuk.
Getar hanya didukung browser Android (bukan iPhone). Notifikasi sistem (di luar tab browser) butuh HTTPS,
jadi saat dashboard dibuka lewat alamat Wi-Fi biasa (`http://192.168.x.x:8501`) yang muncul hanya
peringatan di layar dan getar.

## Tes jalur MQTT lengkap tanpa ESP32

Butuh Mosquitto ([mosquitto.org/download](https://mosquitto.org/download/); Windows: installer,
macOS: `brew install mosquitto`, Linux: `sudo apt install mosquitto`). Buka 3 terminal:

```bash
mosquitto -c mosquitto.conf -v                     # 1. broker
python mqtt_receiver.py --host localhost           # 2. penerima -> soundbridge.db
python fake_publisher.py --chaos                   # 3. pura-pura jadi ESP32 1 dan ESP32 2
streamlit run app.py                               # lalu (admin) pilih "MQTT / Serial (perangkat)"
```

`--chaos` sengaja menyisipkan pesan rusak dan dobel. Yang rusak harus muncul di "Pesan ditolak",
yang dobel harus diabaikan. Coba juga matikan broker sebentar lalu nyalakan lagi: penerima
tersambung ulang sendiri.

## Dengan hardware

1. Laptop dan ESP32 di Wi-Fi yang sama. Cari IP laptop (`ipconfig` / `ip a`).
2. Jalankan `mosquitto -c mosquitto.conf -v`. Kalau ESP32 tidak bisa konek, izinkan port 1883 di firewall.
3. Di firmware ESP32 1 dan ESP32 2, isi Wi-Fi dan `MQTT_HOST` (IP laptop). Format pesan: `MQTT_FORMAT.md`.
4. `python mqtt_receiver.py --host localhost`, lalu `streamlit run app.py`.

Tanpa Wi-Fi: `python serial_receiver.py --port COM5` (lihat MQTT_FORMAT.md, bagian Serial).

## Asisten Gemini (opsional)

1. Buat API key gratis di [Google AI Studio](https://aistudio.google.com/apikey).
2. Salin `.streamlit/secrets.toml.example` menjadi `.streamlit/secrets.toml`, lalu tempel key-mu di situ.
   File ini sudah masuk `.gitignore`. Jangan di-upload, jangan dikirim ke chat, jangan ditaruh di laporan.
3. Jalankan ulang dashboard. Tombol "Pakai Gemini" di bagian Asisten (bawah tab Pemantauan) akan aktif.

Tampilannya berupa chat dengan timestamp. Ada tombol cepat **Ringkasan hari ini** dan **Jelaskan prediksi
terakhir**, plus kolom chat untuk pertanyaan bebas tentang data hari ini. Gemini hanya
menerima konteks dari data yang ada (admin bisa melihatnya di "Konteks yang dikirim ke Gemini") dan diinstruksikan
untuk bilang "data tidak tersedia" daripada mengarang. Model yang dicoba berurutan adalah `gemini-3.8-flash`,
lalu `gemini-3.5-flash-lite`. Model bisa diganti lewat `GEMINI_MODEL` di secrets.toml. Tanpa key, tanpa
internet, atau kalau kuota habis, dashboard memakai jawaban lokal yang dihitung dari data. Semua
tanya-jawab tersimpan dan bisa diunduh untuk contoh interaksi di laporan.

## Ekspor log

Ada tombol unduh CSV di tab Riwayat, atau lewat skrip: `python export_csv.py --since 2026-12-11`
(hasilnya events.csv, actions.csv, nodes.csv, rejected.csv di folder `export/`).

## Isi folder

| File | Isi |
|---|---|
| `MQTT_FORMAT.md` | **Kontrak pesan** untuk tim firmware |
| `protocol.py` | Validator pesan (satu-satunya sumber aturan format) |
| `ingest.py` | Validasi → simpan; dipakai MQTT, Serial, dan simulator |
| `db.py` | Skema SQLite (events, actions, sensor, nodes, rejected) + ekspor CSV |
| `mqtt_receiver.py` | Penerima MQTT (reconnect otomatis, subscribe ulang, tahan pesan rusak) |
| `serial_receiver.py` | Penerima Serial USB (tahan kabel dicabut) |
| Tab Pelabelan Dataset (admin) | Label manual fitur ESP32 1 → tabel `labeled_feedback` → `dataset_feedback_real.csv` |
| `fake_publisher.py` | ESP32 1 + ESP32 2 palsu untuk tes |
| `simulator.py` | Pembuat pesan palsu sesuai format |
| `mosquitto.conf` | Konfigurasi broker untuk LAN |
| `app.py` | Dashboard Streamlit |
| `auth.py` | Login admin/user |
| `assistant.py` | Asisten LLM: konteks dari data, aturan anti-mengarang, panggilan Gemini, jawaban lokal |
| `model_info.py`, `model_metadata.json` | Hasil training dari tim ML untuk tab Metrik Model (ganti file JSON-nya kalau ada training baru) |
| `tests/` | Tes otomatis |
| `.streamlit/config.toml`, `static/` | Tema: font Plus Jakarta Sans (judul) + Manrope (teks) disimpan lokal (lisensi OFL), jadi tetap tampil tanpa internet |

Database: `soundbridge.db` (data asli) dan `soundbridge_sim.db` (simulasi) dibuat otomatis, terpisah
supaya data dummy tidak tercampur dengan data uji asli.
