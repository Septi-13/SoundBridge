"""Asisten LLM (Gemini) SoundBridge Home+ — opsional.

Aturan guideline SIC yang dijaga di sini:
- LLM hanya menerima KONTEKS dari data yang benar-benar ada (log kejadian, bacaan sensor,
  status node, metrik model). Tidak ada audio.
- LLM dilarang mengarang nilai; kalau data tidak ada, harus bilang "data tidak tersedia".
- Saran LLM bukan pengganti sistem keselamatan.
- Kalau Gemini tidak bisa dipakai (tanpa key / offline / kuota habis), dashboard memakai
  penjelasan lokal yang dihitung langsung dari data, jadi sistem inti tidak terganggu.
"""
import json
import os
from datetime import datetime, timedelta

import pandas as pd

import model_info

LABEL_ID = {"tamu": "Tamu", "gedoran_darurat": "Gedoran darurat", "teriakan_alarm": "Teriakan / alarm",
            "background_noise": "Kebisingan latar", "suara_anjing": "Suara anjing", "suara_orang": "Suara orang",
            "klakson_kendaraan": "Klakson kendaraan"}
THRESHOLD = {"teriakan_alarm": 0.75, "gedoran_darurat": 0.75, "suara_anjing": 0.45, "suara_orang": 0.45,
             "klakson_kendaraan": 0.45}  # lainnya 0.70 (= ESP32 2)
DARURAT = {"teriakan_alarm", "gedoran_darurat"}
# Model Gemini: dicoba berurutan. Bisa diganti lewat GEMINI_MODEL di secrets.toml / env.
DEFAULT_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
DISCLAIMER = ("Saran asisten hanya bantuan berbasis data log. Ini bukan pengganti sistem peringatan "
              "darurat (lampu, getar, alarm) atau keputusan keselamatan.")

SYSTEM_INSTRUCTION = """Kamu adalah asisten dashboard SoundBridge Home+, sistem pemberi tahu suara
untuk penghuni Tuli yang tinggal mandiri. Jawab dalam Bahasa Indonesia yang singkat, jelas, dan ramah.

Aturan wajib:
1. Gunakan HANYA fakta yang ada di KONTEKS (JSON). Jangan mengarang nilai sensor, confidence,
   waktu, jumlah kejadian, atau hasil prediksi.
2. Kalau informasi yang ditanyakan tidak ada di KONTEKS atau bernilai null, katakan dengan jelas
   "data tidak tersedia" untuk bagian itu. Jangan menebak.
3. Sebut angka persis seperti di KONTEKS (boleh dibulatkan ke persen).
4. Kalau "sumber_data" adalah "simulasi", sebutkan bahwa datanya simulasi. Kalau metrik model
   bertanda dataset_dummy, sebutkan bahwa model masih dilatih dengan dataset dummy (belum rekaman asli).
5. Rekomendasi hanyalah saran. Untuk kejadian darurat, selalu ingatkan bahwa peringatan di
   perangkat (lampu, getar, alarm) dan tindakan keselamatan nyata tetap yang utama.
6. Logika sistem: kelas "tamu" mencakup ketukan pintu dan bel/panggilan; tamu yang terdengar tanpa
   getaran pintu bisa disaring (status filtered) karena kemungkinan suara TV/HP; gedoran_darurat
   (biasanya getaran kuat 2 + audio keras) dan teriakan_alarm (teriakan atau alarm/sirene) adalah
   kelas darurat; suara_anjing, suara_orang, dan klakson_kendaraan adalah info suara sekitar (bukan
   tamu, bukan darurat, tanpa getar HP); threshold keyakinan 70% untuk tamu, 75% untuk darurat, 45% untuk info suara sekitar.
   Perangkat: ESP32 1 (sensor, mengirim fitur) dan ESP32 2 (Random Forest + OLED + push button untuk
   konfirmasi darurat).
7. Jangan menampilkan JSON mentah. Maksimal sekitar 150 kata kecuali diminta lebih."""


# ------------------------------------------------------------------ konteks
def _f(x, nd=2):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else round(float(x), nd)


def _event_dict(r) -> dict:
    return {"waktu": r.ts.strftime("%Y-%m-%d %H:%M:%S"), "kelas": r.label,
            "confidence": _f(r.confidence), "getar_pintu": int(r.vibration_level), "status": r.status,
            "aksi_pengguna": r.action if isinstance(r.action, str) else None,
            "waktu_respons_detik": _f(r.response_s, 1)}


def sensor_near(sensor: pd.DataFrame, ts, window_s=3) -> dict | None:
    """Bacaan sensor di sekitar waktu kejadian (±window_s)."""
    if sensor is None or sensor.empty:
        return None
    s = sensor[(sensor.ts >= ts - timedelta(seconds=window_s)) & (sensor.ts <= ts + timedelta(seconds=window_s))]
    if s.empty:
        return None
    return {"level_suara_maks_dbfs": _f(s.sound_dbfs.max(), 1),
            "getar_adc_maks": None if s.vibration_raw.isna().all() else int(s.vibration_raw.max()),
            "jumlah_bacaan": int(len(s))}


def build_context(events: pd.DataFrame, sensor: pd.DataFrame, nodes: pd.DataFrame, metrics: dict | None,
                  day, source: str, now: datetime | None = None,
                  max_events: int = 60) -> dict:
    now = now or datetime.now()
    d = events[events.ts.dt.date == day] if not events.empty else events
    valid = d[d.status != "filtered"] if not d.empty else d
    ctx = {"waktu_sekarang": now.strftime("%Y-%m-%d %H:%M:%S"), "sumber_data": source,
           "tanggal_dipilih": str(day)}
    if d.empty:
        ctx["ringkasan_hari"] = None
        ctx["kejadian"] = []
    else:
        tamu = valid[valid.label == "tamu"]
        per_jam = tamu.groupby(tamu.ts.dt.hour).size()
        ctx["ringkasan_hari"] = {
            "total_kejadian_valid": int(len(valid)),
            "tamu": int(len(tamu)),
            "tamu_dibalas_interkom": int(tamu.action.isin(["reply_1", "reply_2"]).sum()),
            "darurat": int(valid.label.isin(DARURAT).sum()),
            "darurat_belum_di_ack": int((valid.status == "escalating").sum()),
            "alarm_palsu_disaring": int((d.status == "filtered").sum()),
            "tidak_direspons": int((valid.action.isna() & (valid.status != "escalating")).sum()),
            "rata_waktu_respons_detik": _f(valid.response_s.mean(), 1) if valid.response_s.notna().any() else None,
            "jam_tamu_terbanyak": int(per_jam.idxmax()) if len(per_jam) else None,
        }
        ctx["kejadian"] = [_event_dict(r) for r in d.tail(max_events).itertuples()]
        if len(d) > max_events:
            ctx["catatan"] = f"hanya {max_events} kejadian terakhir dari {len(d)} yang dikirim"

    if events.empty:
        ctx["prediksi_terakhir"] = None
    else:
        last = events.iloc[-1]
        thr = THRESHOLD.get(last.label, 0.70)
        ctx["prediksi_terakhir"] = {**_event_dict(last), "threshold": thr,
                                    "lolos_threshold": bool(last.confidence >= thr),
                                    "sensor_sekitar_kejadian": sensor_near(sensor, last.ts)}
    if sensor is None or sensor.empty:
        ctx["sensor_saat_ini"] = None
    else:
        c = sensor.iloc[-1]
        ctx["sensor_saat_ini"] = {"waktu": c.ts.strftime("%H:%M:%S"),
                                  "umur_detik": int((now - c.ts.to_pydatetime()).total_seconds()),
                                  "level_suara_dbfs": _f(c.sound_dbfs, 1),
                                  "getar_level": int(c.vibration_level),
                                  "prediksi_jendela": c.label if isinstance(c.label, str) else None,
                                  "confidence_jendela": _f(c.confidence)}
    ctx["status_node"] = None if nodes is None or nodes.empty else [
        {"node": n.node, "online": bool(n.online == 1),
         "terakhir_terlihat": n.last_seen.strftime("%H:%M:%S") if pd.notna(n.last_seen) else None}
        for n in nodes.itertuples()]
    ctx["metrik_model"] = model_info.summary(metrics)
    return ctx


TASKS = {
    "ringkasan": "Buat ringkasan harian untuk tanggal_dipilih: jumlah tamu dan yang dibalas, kejadian "
                 "darurat (sebut jamnya), alarm palsu yang disaring, kejadian yang tidak direspons, lalu "
                 "1-2 rekomendasi praktis.",
    "jelaskan": "Jelaskan prediksi_terakhir: kenapa sistem memprediksi kelas itu, apakah confidence lolos "
                "threshold, bagaimana peran sensor getar pintu dan level suara (sensor_sekitar_kejadian), "
                "dan apa artinya bagi penghuni. Tutup dengan saran singkat.",
    "tanya": "Jawab pertanyaan pengguna berikut berdasarkan KONTEKS saja:",
}


def build_prompt(task: str, ctx: dict, question: str | None = None) -> str:
    q = f"\n{question.strip()}" if task == "tanya" and question else ""
    return f"TUGAS: {TASKS[task]}{q}\n\nKONTEKS:\n{json.dumps(ctx, ensure_ascii=False, indent=1)}"


# ------------------------------------------------------------------ Gemini
class LLMUnavailable(Exception):
    pass


def ask_gemini(prompt: str, api_key: str, models: list[str] | None = None) -> tuple[str, str]:
    """Kembalikan (jawaban, model). Lempar LLMUnavailable dengan alasan yang mudah dipahami."""
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError:
        raise LLMUnavailable("paket google-genai belum terpasang (pip install google-genai)")
    if not api_key:
        raise LLMUnavailable("API key belum diisi")
    # timeout 40 dtk supaya dashboard tidak menggantung kalau koneksi lambat
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=40_000))
    # Model Gemini 3.x "berpikir" dulu, dan token berpikir ikut dihitung di batas output.
    # Batas dinaikkan + level berpikir rendah supaya jawaban tidak terpotong dan lebih cepat.
    base = dict(system_instruction=SYSTEM_INSTRUCTION, temperature=0.2, max_output_tokens=4096)
    with_thinking = types.GenerateContentConfig(**base, thinking_config=types.ThinkingConfig(
        thinking_level=types.ThinkingLevel.LOW))
    plain = types.GenerateContentConfig(**base)
    last_err = None
    for model in models or DEFAULT_MODELS:
        for cfg in (with_thinking, plain):
            try:
                resp = client.models.generate_content(model=model, contents=prompt, config=cfg)
            except errors.ClientError as e:
                msg = str(e)
                if e.code in (400, 401, 403) and "API key" in msg:
                    raise LLMUnavailable("API key ditolak Google. Cek lagi key di secrets.toml")
                if e.code == 400 and "think" in msg.lower() and cfg is with_thinking:
                    continue  # model ini tidak mendukung thinking_level -> coba tanpa
                last_err = f"{model}: {e.code} {getattr(e, 'message', '') or ''}".strip()
                break  # 404 model tidak ada / 429 kuota habis -> model berikutnya
            except errors.ServerError as e:
                last_err = f"{model}: server Gemini error {e.code}"
                break
            except Exception as e:  # tanpa internet, DNS, timeout
                raise LLMUnavailable(f"tidak bisa menghubungi Gemini ({type(e).__name__})")
            text = (resp.text or "").strip()
            cands = getattr(resp, "candidates", None)
            finish = str(getattr(cands[0], "finish_reason", "")) if cands else ""
            if not text:
                last_err = f"{model}: jawaban kosong ({finish or 'tanpa alasan'})"
                break
            if "MAX_TOKENS" in finish:
                text += "\n\n_(Jawaban terpotong karena terlalu panjang. Coba pertanyaan yang lebih spesifik.)_"
            return text, model
    raise LLMUnavailable(f"semua model gagal ({last_err})")


# ------------------------------------------------------------------ cadangan lokal (tanpa LLM)
def local_answer(task: str, ctx: dict) -> str:
    sim_note = "\n\n_Catatan: data ini simulasi._" if ctx.get("sumber_data") == "simulasi" else ""
    if task == "ringkasan":
        r = ctx.get("ringkasan_hari")
        if not r:
            return f"Data tidak tersedia: tidak ada kejadian pada {ctx['tanggal_dipilih']}." + sim_note
        dar = [e for e in ctx["kejadian"] if e["kelas"] in DARURAT and e["status"] != "filtered"]
        dar_txt = ": " + ", ".join(f"{LABEL_ID.get(e['kelas'], e['kelas'])} pukul {e['waktu'][11:16]}" for e in dar) if dar else ""
        jam = f" Tamu paling sering datang sekitar pukul {r['jam_tamu_terbanyak']:02d}.00." \
            if r["jam_tamu_terbanyak"] is not None else ""
        return (f"- Ada **{r['tamu']} tamu**, {r['tamu_dibalas_interkom']} di antaranya dibalas "
                f"lewat interkom.{jam}\n- **{r['darurat']} kejadian darurat**{dar_txt}.\n"
                f"- **{r['alarm_palsu_disaring']} alarm palsu** dari TV/HP berhasil disaring sensor getar.\n"
                f"- {r['tidak_direspons']} kejadian tidak direspons." + sim_note)
    if task == "jelaskan":
        p = ctx.get("prediksi_terakhir")
        if not p:
            return "Data tidak tersedia: belum ada prediksi yang tercatat." + sim_note
        kelas = LABEL_ID.get(p["kelas"], p["kelas"])
        lolos = "lolos" if p["lolos_threshold"] else "**di bawah**"
        getar = {0: "tidak ada getaran", 1: "getaran ringan", 2: "getaran kuat"}[p["getar_pintu"]]
        s = p.get("sensor_sekitar_kejadian")
        suara = (f"level suara maksimum sekitar kejadian {s['level_suara_maks_dbfs']} dBFS"
                 if s and s.get("level_suara_maks_dbfs") is not None else "data level suara tidak tersedia")
        why = {
            "tamu": ("Suara tamu disertai getaran pintu, jadi tercatat sebagai tamu asli." if p["getar_pintu"] >= 1
                     else "Suara tamu tanpa getaran pintu disaring karena kemungkinan berasal dari TV/HP."
                     if p["status"] == "filtered" else "Suara bel/panggilan dikenali model (tidak wajib ada getaran)."),
            "teriakan_alarm": "Pola suara teriakan atau alarm/sirene dikenali model.",
            "gedoran_darurat": ("Getaran kuat + audio keras menandakan pintu digedor, jadi status darurat."
                                if p["getar_pintu"] == 2 else "Pola suara gedoran keras dikenali model."),
            "background_noise": "Suara dianggap kebisingan latar biasa.",
        }.get(p["kelas"], "")
        status = {"notified": "pengguna sudah diberi tahu", "filtered": "kejadian disaring",
                  "escalating": "darurat aktif, menunggu konfirmasi",
                  "acknowledged": "sudah dikonfirmasi", "replied": "sudah dibalas lewat interkom"}.get(p["status"],
                                                                                                    p["status"])
        txt = (f"Prediksi terakhir pukul {p['waktu'][11:19]}: **{kelas}** dengan confidence "
               f"**{p['confidence']:.0%}**, {lolos} threshold {p['threshold']:.0%}. Sensor pintu mencatat {getar}, "
               f"{suara}. {why} Status: {status}.")
        if p["kelas"] in DARURAT:
            txt += f"\n\n{DISCLAIMER}"
        return txt + sim_note
    return ("Pertanyaan bebas butuh Gemini. Isi API key di `.streamlit/secrets.toml` lalu nyalakan "
            "\"Pakai Gemini\". Ringkasan dan penjelasan prediksi tetap bisa dibuat tanpa LLM.")
