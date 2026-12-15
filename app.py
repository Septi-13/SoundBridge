"""SoundBridge Home+ — Dashboard Streamlit.

    streamlit run app.py

Masuk sebagai admin (semua tab) atau user/penghuni (tanpa tab Metrik Model). Akun diatur di
.streamlit/secrets.toml (lihat secrets.toml.example dan auth.py).

Sumber data dipilih admin: "Simulasi" mengisi database dengan data contoh; "MQTT / Serial"
membaca database yang diisi mqtt_receiver.py / serial_receiver.py dari Node Pintu.
"""
import html
import json
import os
import random
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st
import streamlit.components.v1 as components

import assistant
import auth
import db
import ingest
import model_info
import protocol
import simulator as sim

st.set_page_config(page_title="SoundBridge Home+", page_icon=":material/hearing:", layout="wide")

# Mode terang/gelap mengikuti pengaturan perangkat (atau menu Settings -> Theme)
DARK = getattr(getattr(st.context, "theme", None), "type", None) == "dark"
T = (dict(tx="#e8ebf2", tx2="#a9b0bf", card="#1a1f2a", line="#2a3140", bar="#c9d1e0", grid="#2a3140",
          idbg="#0b0d12", idline="#262c3a", off="#1b1f29") if DARK else
     dict(tx="#14171f", tx2="#4b5263", card="#ffffff", line="#e6e8ee", bar="#2b3240", grid="#eef0f4",
          idbg="linear-gradient(180deg,#f2f7ff,#fff)", idline="#d7e3f6", off="#e7ebf2"))

# Font lokal (static/, diatur di .streamlit/config.toml) juga untuk grafik Plotly
pio.templates["soundbridge"] = go.layout.Template(layout=dict(
    font=dict(family="Manrope, sans-serif", color=T["tx"]),
    title=dict(font=dict(family="Plus Jakarta Sans, sans-serif")),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)"))
pio.templates.default = ("plotly_dark" if DARK else "plotly") + "+soundbridge"

APP_DIR = Path(__file__).parent
SETTINGS = APP_DIR / "settings.json"
MODES = ["Simulasi", "MQTT / Serial (perangkat)"]

# ---------------------------------------------------------------- label & warna
LABEL_INFO = {  # (nama tampilan, ikon, warna)
    "tamu":             ("Tamu", "door", "#2a78d6"),
    "gedoran_darurat":  ("Gedoran darurat", "alert", "#e8740c"),
    "teriakan_alarm":   ("Teriakan / alarm", "alert", "#d62a2a"),
    "background_noise": ("Kebisingan latar", "volume", "#9aa0a6"),
    # info suara sekitar: tampil di tabel + notifikasi kecil, tanpa getar
    "suara_anjing":      ("Suara anjing", "volume", "#8a5a2b"),
    "suara_orang":       ("Suara orang", "user", "#14998a"),
    "klakson_kendaraan": ("Klakson", "volume", "#5b7894"),
}
INFO = {"suara_anjing", "suara_orang", "klakson_kendaraan"}
CLASSES = ["tamu", "gedoran_darurat", "teriakan_alarm"]  # kelas yang dikirim sebagai kejadian


class _Fallback(dict):
    """Label tak dikenal (mis. dari firmware versi lain) tetap tampil, tidak bikin dashboard error."""
    def __init__(self, data, make):
        super().__init__(data); self.make = make

    def __missing__(self, key):
        return self.make(key)


LABEL_INFO = _Fallback(LABEL_INFO, lambda k: (str(k), "volume", "#9aa0a6"))
COLORS = _Fallback({k: v[2] for k, v in LABEL_INFO.items()}, lambda k: "#9aa0a6")
NAMES = _Fallback({k: v[0] for k, v in LABEL_INFO.items()}, lambda k: str(k))
# ambang keyakinan = Receiver_Node.ino (ESP32 2): darurat 75%, tamu 70%, info suara sekitar 45%
THRESHOLD = _Fallback({"teriakan_alarm": 0.75, "gedoran_darurat": 0.75, "suara_anjing": 0.45,
                       "suara_orang": 0.45, "klakson_kendaraan": 0.45}, lambda k: 0.70)
AMAN_COLOR = "#2e7d4f"
TILE_COLORS = {"blue": "#2a78d6", "amber": "#d98a0b", "red": "#d62a2a", "grey": "#6b7280", "purple": "#6d3fd6",
               "green": "#1baf6a"}
PILL = {"notified": ("Diberitahukan", "#2a78d6"), "filtered": ("Disaring", "#6b7280"),
        "escalating": ("Darurat aktif", "#d62a2a"), "acknowledged": ("Dikonfirmasi", "#6d3fd6"),
        "replied": ("Dibalas", "#1baf6a")}
NODE_NAMES = {"node1": "ESP32 1 · Sensor", "node2": "ESP32 2 · Output"}
ACTION_ID = {"reply_1": "Balasan 1: “Sebentar, saya keluar”",
             "reply_2": "Balasan 2: “Taruh paket di teras”", "ack": "Konfirmasi"}

# Ikon garis sederhana (SVG) pengganti emoji
ICONS = {
    "bell": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    "door": '<path d="M13 4h3a2 2 0 0 1 2 2v14"/><path d="M2 20h3"/><path d="M13 20h9"/><path d="M10 12v.01"/>'
            '<path d="M13 4.56v16.16a1 1 0 0 1-1.24.97L5 20V5.56a2 2 0 0 1 1.52-1.94l4-1A2 2 0 0 1 13 4.56Z"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/>'
             '<path d="M12 9v4"/><path d="M12 17h.01"/>',
    "check": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "volume": '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>',
    "mic": '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/>'
           '<line x1="12" x2="12" y1="19" y2="22"/>',
    "act": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    "user": '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10"/><path d="m9 12 2 2 4-4"/>',
    "spark": '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
}


def icon(name, size=18, color="currentColor", sw=2):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" '
            f'style="vertical-align:-3px;flex:none">{ICONS[name]}</svg>')


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def darker(hex_color: str, f: float = 0.78) -> str:
    h = hex_color.lstrip("#")
    return "#" + "".join(f"{int(int(h[i:i + 2], 16) * f):02x}" for i in (0, 2, 4))


def lighter(hex_color: str, f: float = 0.5) -> str:
    """Campur warna dengan putih (f=0 asli, f=1 putih), untuk teks berwarna di mode gelap."""
    h = hex_color.lstrip("#")
    return "#" + "".join(f"{int(int(h[i:i + 2], 16) + (255 - int(h[i:i + 2], 16)) * f):02x}" for i in (0, 2, 4))


def pill(text, color):
    style = (f"background:{rgba(color, .24)};color:{lighter(color, .55)};box-shadow:inset 0 0 0 1px {rgba(color, .5)}"
             if DARK else f"background:{rgba(color, .13)};color:{darker(color, .85)}")
    return f"<span class='pill' style='{style}'>{html.escape(str(text))}</span>"


def tiles(items, cols=None):
    """Kotak angka berwarna. items: (label, nilai, warna, tooltip)."""
    body = "".join(
        f'<div class="tile" title="{tip}" style="background:{rgba(TILE_COLORS[c], .16 if DARK else .07)};'
        f'border-color:{rgba(TILE_COLORS[c], .5 if DARK else .35)}"><div class="lbl" style="color:'
        f'{lighter(TILE_COLORS[c], .55) if DARK else darker(TILE_COLORS[c], .8)}">{lbl}</div>'
        f'<div class="val" style="color:{lighter(TILE_COLORS[c], .35) if DARK else darker(TILE_COLORS[c], .75)}">'
        f'{val}</div></div>'
        for lbl, val, c, tip in items)
    n = cols or len(items)
    st.markdown(f'<div class="tiles" style="grid-template-columns:repeat({n},1fr)">{body}</div>',
                unsafe_allow_html=True)


def panel_title(text, ic=None):
    st.markdown(f'<p class="panel-title">{icon(ic) + " " if ic else ""}{text}</p>', unsafe_allow_html=True)


def html_table(header, rows, widths=None, right=()):
    cg = "<colgroup>" + "".join(f"<col style='width:{w}%'>" for w in widths) + "</colgroup>" if widths else ""
    th = "".join(f"<th{' class=num' if i in right else ''}>{h}</th>" for i, h in enumerate(header))
    trs = "".join("<tr>" + "".join(f"<td{' class=num' if i in right else ''}>{c}</td>" for i, c in enumerate(r))
                  + "</tr>" for r in rows)
    st.markdown(f"<div class='tblwrap'><table class='sbtable'>{cg}<tr>{th}</tr>{trs}</table></div>",
                unsafe_allow_html=True)


def chart(fig, height):
    fig.update_layout(height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(t=10, l=10, r=10, b=10), legend_title=None)
    fig.update_xaxes(gridcolor=T["grid"]); fig.update_yaxes(gridcolor=T["grid"])
    st.plotly_chart(fig, use_container_width=True, theme=None, config={"displayModeBar": False})


def get_secret(name):
    """Ambil dari .streamlit/secrets.toml, lalu dari environment variable. Jangan taruh key di kode."""
    try:
        v = st.secrets.get(name)
    except Exception:  # file secrets.toml belum ada
        v = None
    return v or os.getenv(name)


# ---------------------------------------------------------------- gaya tampilan
st.markdown("""<style>
/* cadangan kalau static/ tidak tersaji (mis. lupa upload): ambil font yang sama dari Google Fonts */
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');
/* panel buatan sendiri selalu berlatar putih -> teksnya dipaksa gelap, aman walau tema gelap aktif */
.st-key-nodepanel,.st-key-gaugepanel,[class*="st-key-panel_"],.tblwrap,.who,.st-key-loginbox{color:#14171f}
.st-key-nodepanel p,.st-key-gaugepanel p,[class*="st-key-panel_"] p,.tblwrap td,.who div{color:#14171f}
[data-testid="stMain"]{background:linear-gradient(180deg,#f7f9fd 0%,#ffffff 60%)}
[data-testid="stSidebarHeader"]{height:2.2rem;min-height:2.2rem;padding-top:.4rem;padding-bottom:0}
[data-testid="stSidebarUserContent"]{padding-top:0}
.brand{display:flex;align-items:center;gap:10px;font-family:'Plus Jakarta Sans',sans-serif;font-weight:800;
  font-size:1.35rem;line-height:1.2;margin:0 0 16px}
.logo{width:36px;height:36px;border-radius:10px;background:linear-gradient(135deg,#2a78d6,#1d5aa6);
  display:grid;place-items:center;flex:none}
.who{background:#fff;border:1px solid #e6e8ee;border-radius:12px;padding:10px 12px;display:flex;gap:10px;
  align-items:center;margin-bottom:12px}
.av{width:34px;height:34px;border-radius:50%;display:grid;place-items:center;flex:none}
.statuscard{border-radius:16px;padding:20px 24px;color:#fff;margin-bottom:14px;display:flex;align-items:center;
  gap:16px;box-shadow:0 10px 24px -12px rgba(0,0,0,.35)}
.statuscard .ic{width:54px;height:54px;border-radius:14px;background:rgba(255,255,255,.18);display:grid;
  place-items:center;flex:none}
.statuscard h1{color:#fff;margin:0;padding:0;font-size:2rem;font-family:'Plus Jakarta Sans',sans-serif;font-weight:800}
.statuscard p{margin:4px 0 0;opacity:.92;font-size:1.02rem}
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-bottom:18px}
.tile{border-radius:12px;padding:14px 16px;border:1px solid}
.tile .lbl{font-size:.84rem;margin-bottom:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile .val{font-family:'Plus Jakarta Sans',sans-serif;font-weight:800;font-size:1.9rem;line-height:1.2}
.tblwrap{border:1px solid #e6e8ee;border-radius:12px;overflow:hidden;background:#fff}
.sbtable{width:100%;border-collapse:collapse;font-size:.86rem;table-layout:fixed;margin:0}
.sbtable th{text-align:left;font-weight:500;color:#5b6272;background:#f8f9fb;padding:8px 10px;border-bottom:1px solid #e6e8ee;white-space:nowrap}
.sbtable td{padding:7px 10px;border-bottom:1px solid #f0f1f4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sbtable td.num{text-align:right}
.sbtable.live th,.sbtable.live td{text-align:center}
.sbtable.live td.aksi{text-align:left}
.pill{display:inline-block;padding:2px 9px;border-radius:7px;font-size:.78rem;font-weight:700}
.st-key-nodepanel,[class*="st-key-panel_"]{background:#fff;border:1px solid #e6e8ee;border-radius:14px;padding:16px 18px}
.sensorval{font-size:.9rem;color:#3b4150}.sensorval b{font-family:'Plus Jakarta Sans',sans-serif;margin-left:6px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:8px}
.panel-title{font-family:'Plus Jakarta Sans',sans-serif;font-weight:700;font-size:1.15rem;margin:0 0 8px}
.lowconf{font-size:.85rem;text-align:center;margin-top:-6px}
.chip{display:inline-block;background:#f1f3f7;border:1px solid #e3e6ec;border-radius:999px;padding:2px 10px;
  margin:0 6px 6px 0;font-size:.8rem;font-family:ui-monospace,Menlo,Consolas,monospace;color:#3b4150}
.disc{display:flex;gap:8px;align-items:flex-start;font-size:.84rem;color:#6b4e0b;background:#fdf7ea;
  border:1px solid #f0dcae;border-radius:10px;padding:8px 12px;margin-top:8px}
.st-key-loginbox{background:#fff;border:1px solid #e6e8ee;border-radius:16px;padding:26px 28px;
  box-shadow:0 14px 30px -18px rgba(0,0,0,.35)}
/* filter kelas (pills) ikut warna kelas */
.st-key-filter_kelas button{border-width:1.5px!important;font-weight:700}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(1){background:rgba(42,120,214,.12)!important;border-color:#2a78d6!important;color:#1f5aa0!important}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(2){background:rgba(232,116,12,.12)!important;border-color:#e8740c!important;color:#a4520a!important}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(3){background:rgba(214,42,42,.12)!important;border-color:#d62a2a!important;color:#a51f1f!important}
.st-key-filter_kelas button[aria-pressed="false"]{background:#fff!important;border-color:#dcdfe5!important;color:#9aa0a6!important}
.st-key-filter_kelas button[aria-pressed="false"] p{text-decoration:line-through}
/* ---------- tampilan HP / layar sempit ---------- */
@media (max-width: 768px){
  [data-testid="stMainBlockContainer"]{padding-left:.75rem;padding-right:.75rem;padding-top:3rem}
  .tiles{grid-template-columns:repeat(2,1fr)!important;gap:10px;margin-bottom:14px}
  .tile:last-child:nth-child(odd){grid-column:1/-1}
  .tile{padding:10px 12px}
  .tile .lbl{font-size:.78rem;white-space:normal}
  .tile .val{font-size:1.45rem}
  .statuscard{padding:14px 16px;border-radius:14px;gap:12px}
  .statuscard .ic{width:42px;height:42px}
  .statuscard h1{font-size:1.3rem;line-height:1.3}
  .statuscard p{font-size:.86rem}
  .tblwrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
  .sbtable{min-width:520px}
  .sbtable.live{min-width:0;font-size:.78rem}
  .sbtable.live th,.sbtable.live td{padding:6px 3px}
  .sbtable.live col:nth-child(4),.sbtable.live col:nth-child(6),
  .sbtable.live th:nth-child(4),.sbtable.live td:nth-child(4),
  .sbtable.live th:nth-child(6),.sbtable.live td:nth-child(6){display:none}
  .sbtable.live .pill{padding:2px 6px;font-size:.72rem}
  .st-key-nodepanel,.st-key-gaugepanel,[class*="st-key-panel_"]{padding:12px 12px!important}
  .panel-title{font-size:1.05rem}
  [data-testid="stTabs"] button p{font-size:.85rem}
}
</style>""", unsafe_allow_html=True)

st.markdown(f"""<style>
/* kotak identifikasi suara (di dalam panel Sensor waktu nyata) */
.idbox{{background:{T["idbg"]};border:1px solid {T["idline"]};border-radius:14px;padding:14px 16px;
  display:flex;flex-direction:column;gap:8px}}
.idbox .idh{{font-size:.75rem;letter-spacing:.05em;text-transform:uppercase;font-weight:700;color:{T["tx2"]}}}
.idbox .eq{{display:flex;gap:4px;align-items:flex-end;height:104px}}
.idbox .col{{display:flex;flex-direction:column-reverse;gap:3px;flex:1}}
.idbox .seg{{height:7px;border-radius:2px;background:{T["off"]}}}
.idbox .lab{{display:flex;align-items:center;gap:9px}}
.idbox .lab i{{width:12px;height:12px;border-radius:4px;display:block;flex:none}}
.idbox .lab b{{font-family:'Plus Jakarta Sans',sans-serif;font-size:1.35rem;font-weight:800;color:{"#fff" if DARK else T["tx"]};line-height:1.2}}
.idbox .sub{{font-size:.84rem;color:{T["tx2"]}}}
.idbox .pill{{align-self:flex-start}}
</style>""", unsafe_allow_html=True)

if DARK:  # warna panel buatan sendiri untuk mode gelap
    st.markdown(f"""<style>
.st-key-nodepanel,.st-key-gaugepanel,[class*="st-key-panel_"],.tblwrap,.who,.st-key-loginbox{{color:{T["tx"]}}}
.st-key-nodepanel p,.st-key-gaugepanel p,[class*="st-key-panel_"] p,.tblwrap td,.who div{{color:{T["tx"]}}}
[data-testid="stMain"]{{background:linear-gradient(180deg,#0f1218 0%,#121620 60%)}}
.who,.tblwrap,.st-key-nodepanel,[class*="st-key-panel_"],.st-key-loginbox{{background:{T["card"]};border-color:{T["line"]}}}
.sbtable th{{color:{T["tx2"]};background:#202634;border-bottom-color:{T["line"]}}}
.sbtable td{{border-bottom-color:{T["line"]}}}
.sensorval{{color:{T["tx2"]}}}.sensorval b{{color:{T["tx"]}}}
.chip{{background:#202634;border-color:{T["line"]};color:{T["tx"]}}}
.disc{{background:rgba(217,138,11,.12);border-color:rgba(217,138,11,.45);color:#f3d9a4}}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(1){{background:rgba(42,120,214,.22)!important;color:#9cc3ff!important}}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(2){{background:rgba(232,116,12,.22)!important;color:#ffbe85!important}}
.st-key-filter_kelas button[aria-pressed="true"]:nth-of-type(3){{background:rgba(214,42,42,.22)!important;color:#ff9c9c!important}}
.st-key-filter_kelas button[aria-pressed="false"]{{background:{T["card"]}!important;border-color:{T["line"]}!important;color:#6b7280!important}}
.statuscard{{box-shadow:0 10px 24px -12px rgba(0,0,0,.8)}}
</style>""", unsafe_allow_html=True)

BRAND = (f'<div class="brand"><div class="logo">{icon("bell", 20, "#fff")}</div>SoundBridge Home+</div>')

# ---------------------------------------------------------------- login
USERS, DEMO_USERS = auth.load_users(st.secrets)  # secrets.toml lokal atau menu Secrets di Streamlit Cloud

if "role" not in st.session_state:
    _, mid, _ = st.columns([1, 1.1, 1])
    with mid:
        st.write(""); st.write("")
        with st.container(key="loginbox"):
            st.markdown(BRAND.replace('class="brand"', 'class="brand" style="justify-content:center"'),
                        unsafe_allow_html=True)
            st.markdown(f"<p style='text-align:center;color:{T['tx2']};margin:-6px 0 14px'>"
                        "Silakan masuk ke akun Anda</p>", unsafe_allow_html=True)
            with st.form("login", border=False):
                username = st.text_input("Nama pengguna")
                password = st.text_input("Kata sandi", type="password")
                if st.form_submit_button("Masuk", type="primary", use_container_width=True):
                    role = auth.check(USERS, username, password)
                    if role:
                        st.session_state.role, st.session_state.username = role, username.strip()
                        st.rerun()
                    st.error("Nama pengguna atau kata sandi salah.")
    st.stop()

ROLE = st.session_state.role
IS_ADMIN = ROLE == "admin"


def read_mode():
    try:
        m = json.loads(SETTINGS.read_text()).get("mode")
    except (OSError, ValueError):
        m = None
    return m if m in MODES else MODES[0]


# ---------------------------------------------------------------- sidebar
NOTIF_HTML = """
<button id="b" style="width:100%;padding:8px 10px;border-radius:9px;border:1px solid #d9dce3;background:#fff;
 font:600 13px Manrope,sans-serif;color:#2b3040;cursor:pointer">Aktifkan notifikasi &amp; getar</button>
<div id="s" style="font:12px Manrope,sans-serif;color:#4b5263;margin-top:4px"></div>
<script>
const P = window.parent, b = document.getElementById('b'), s = document.getElementById('s');
function show(){
  const N = P.Notification;
  if (!N) { s.textContent = 'Notifikasi sistem tidak didukung di browser ini; getar dan peringatan layar tetap aktif.'; return; }
  if (!P.isSecureContext) { s.textContent = 'Notifikasi sistem butuh HTTPS; getar dan peringatan layar tetap aktif.'; return; }
  s.textContent = N.permission === 'granted' ? 'Notifikasi aktif.' : N.permission === 'denied' ? 'Notifikasi diblokir di pengaturan browser.' : '';
}
let last = '';
window.addEventListener('storage', ev => {   // kejadian baru dari dashboard -> getarkan HP dari bingkai ini
  if (ev.key !== 'sb-alert' || !ev.newValue) return;
  try {
    const a = JSON.parse(ev.newValue);
    if (a.id === last) return; last = a.id;
    try { navigator.vibrate && navigator.vibrate(a.p); } catch (e) {}
    try { P.navigator.vibrate && P.navigator.vibrate(a.p); } catch (e) {}
  } catch (e) {}
});
b.onclick = async () => {
  try { P.navigator.vibrate && P.navigator.vibrate(120); } catch (e) {}
  try { if (P.Notification && P.isSecureContext) await P.Notification.requestPermission(); } catch (e) {}
  show();
};
show();
</script>"""

with st.sidebar:
    st.markdown(BRAND, unsafe_allow_html=True)
    ac = "#6d3fd6" if IS_ADMIN else "#1d5aa6"
    st.markdown(f'<div class="who"><div class="av" style="background:{rgba(ac, .1)}">'
                f'{icon("shield" if IS_ADMIN else "user", 18, ac)}</div><div>'
                f'<div style="font-weight:700">{html.escape(st.session_state.username)}</div>'
                f'{pill("Admin" if IS_ADMIN else "User", ac)}</div></div>', unsafe_allow_html=True)
    if IS_ADMIN:
        cur = read_mode()
        mode = st.radio("Sumber data", MODES, index=MODES.index(cur))
        if mode != cur:
            SETTINGS.write_text(json.dumps({"mode": mode}))
    else:
        mode = read_mode()
    con = db.connect(db.SIM_DB_PATH if mode == "Simulasi" else db.DB_PATH)
    if IS_ADMIN:
        if mode == "Simulasi" and st.button("Isi ulang riwayat 7 hari", icon=":material/restart_alt:"):
            for t in ("events", "actions", "nodes", "sensor", "rejected"):
                con.execute(f"DELETE FROM {t}")
            con.commit()
            st.session_state.pop("pending", None)
            st.session_state.pop("last_sensor", None)
        rej = db.load_rejected(con, 20)
        with st.expander(f"Pesan ditolak ({len(rej)})"):
            if rej.empty:
                st.write("Belum ada.")
            for r in rej.itertuples():
                st.markdown(f"{r.ts:%d/%m %H:%M:%S} `{r.topic}`: {r.reason}")
    components.html(NOTIF_HTML.replace("#d9dce3", T["line"]).replace("background:#fff", f"background:{T['card']}")
                    .replace("color:#2b3040", f"color:{T['tx']}").replace("color:#4b5263", f"color:{T['tx2']}"), height=74)
    if st.button("Keluar", icon=":material/logout:"):
        for k in ("role", "username", "seen_event"):
            st.session_state.pop(k, None)
        st.rerun()


# ---------------------------------------------------------------- simulasi
def ensure_seed():
    if con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0:
        for ts, t, p in sim.history():
            ingest.handle(con, t, p, source="sim", rx_ts=ts.isoformat())
    if "pending" not in st.session_state:
        st.session_state.pending = []      # balasan yang dijadwalkan
        st.session_state.node1 = sim.FakeNode1()
        ingest.handle(con, *sim.status("node1", True), source="sim")
        ingest.handle(con, *sim.status("node2", True), source="sim")


def sim_tick():
    """Satu langkah simulasi, lewat jalur validasi yang sama dengan MQTT."""
    now = datetime.now()
    last = st.session_state.get("last_sensor", now - timedelta(seconds=90))
    t = last + timedelta(seconds=1)
    while t <= now:  # bacaan sensor tiap 1 dtk sejak tick sebelumnya
        ingest.handle(con, *st.session_state.node1.sensor(t), source="sim", rx_ts=t.isoformat())
        t += timedelta(seconds=1)
    st.session_state.last_sensor = t - timedelta(seconds=1)
    ingest.handle(con, *sim.heartbeat("node1"), source="sim")
    ingest.handle(con, *sim.heartbeat("node2"), source="sim")
    if random.random() < 0.12:
        t, p, ev = st.session_state.node1.event()
        ingest.handle(con, t, p, source="sim")
        act = sim.action_for(ev)
        if act:
            st.session_state.pending.append((now + timedelta(seconds=act[2]), act[0], act[1]))
    due = [x for x in st.session_state.pending if x[0] <= now]
    st.session_state.pending = [x for x in st.session_state.pending if x[0] > now]
    for _, t, p in due:
        ingest.handle(con, t, p, source="sim")


if mode == "Simulasi":
    ensure_seed()


# ---------------------------------------------------------------- sensor waktu nyata
def svg_bars(values, colors, titles, symmetric=True, height=120, w=1000):
    """Grafik batang bulat ala ikon gelombang suara (SVG murni, ringan, tanpa Plotly)."""
    n = max(len(values), 1)
    pad = 6
    step = (w - 2 * pad) / n
    sw = max(min(step * 0.42, 7), 2)
    mid = height / 2
    lines = []
    for i, (v, c, t) in enumerate(zip(values, colors, titles)):
        x = pad + step * (i + 0.5)
        if symmetric:
            h = max(v, 0.04) * (height / 2 - sw)
            y1, y2 = mid - h, mid + h
        else:
            h = max(v, 0.04) * (height - 2 * sw)
            y1, y2 = height - sw - h, height - sw
        lines.append(f'<line x1="{x:.1f}" y1="{y1:.1f}" x2="{x:.1f}" y2="{y2:.1f}" stroke="{c}" '
                     f'stroke-width="{sw:.1f}" stroke-linecap="round"><title>{t}</title></line>')
    return (f'<svg viewBox="0 0 {w} {height}" preserveAspectRatio="none" style="width:100%;height:{height}px;'
            f'display:block">{"".join(lines)}</svg>')


def id_box(s, df, now):
    """Kotak identifikasi: equalizer = tingkat suara 12 detik terakhir, lalu suara yang dikenali ESP32 2."""
    lv = (((s.sound_dbfs.tail(12) + 70) / 60).clip(0, 1) * 10).round().astype(int).tolist()
    lv = [0] * (12 - len(lv)) + lv
    cols = []
    for l in lv:
        segs = []
        for k in range(10):
            c = "#22c55e" if k < 5 else "#eab308" if k < 8 else "#ef4444"
            glow = f";box-shadow:0 0 6px {rgba(c, .6)}" if DARK else ""
            segs.append(f'<div class="seg" style="background:{c}{glow}"></div>' if k < l else '<div class="seg"></div>')
        cols.append(f'<div class="col">{"".join(segs)}</div>')
    shown = df[df.status != "filtered"] if not df.empty else df
    e = shown.iloc[-1] if len(shown) else None
    if e is not None and e.ts > now - timedelta(seconds=30):
        color = COLORS[e.label]
        name, sub = NAMES[e.label], f"keyakinan {e.confidence:.0%} · {e.ts:%H.%M.%S}"
        tag = pill("Info suara sekitar", color) if e.label in INFO else pill(*PILL.get(e.status, (e.status, "#6b7280")))
    else:
        color, name, tag = "#6b7280", "Tidak ada suara dikenali", ""
        sub = "Hanya suara latar" + (f" · terakhir: {NAMES[e.label]} {e.ts:%H.%M.%S}" if e is not None else "")
    st.markdown(f'<div class="idbox"><div class="idh">Identifikasi suara</div><div class="eq">{"".join(cols)}</div>'
                f'<div class="lab"><i style="background:{color}"></i><b{" style=font-size:1.05rem" if not tag else ""}>'
                f'{html.escape(name)}</b></div>'
                f'<div class="sub">{sub}</div>{tag}</div>', unsafe_allow_html=True)


def sensor_panel(df=None, now=None):
    """Data sensor waktu nyata: tingkat suara INMP441 + getaran SW-420 + kotak identifikasi suara."""
    s = db.load_sensor(con, 90)
    with st.container(key="panel_sensor"):
        panel_title("Sensor waktu nyata", "act")
        if s.empty:
            st.markdown("Belum ada bacaan sensor dari ESP32 1.")
            return
        cur = s.iloc[-1]
        s = s.tail(60)
        c1, c3 = st.columns([2.6, 1], gap="large")
        with c3:
            id_box(s, df if df is not None else db.load_events(con), now or datetime.now())
        with c1:
            st.markdown(f"<div class='sensorval'>{icon('mic', 16)} Tingkat suara <b>{cur.sound_dbfs:.0f} dBFS</b>"
                        f"</div>", unsafe_allow_html=True)
            amp = (((s.sound_dbfs + 70) / 60).clip(0, 1) ** 1.6).rolling(3, center=True, min_periods=1).mean()
            colors = [COLORS[l] if isinstance(l, str) and l != "background_noise" else T["bar"] for l in s.label]
            titles = [f"{t:%H:%M:%S} · {d:.1f} dBFS" + (f" · {NAMES[l]}" if isinstance(l, str) else "")
                      for t, d, l in zip(s.ts, s.sound_dbfs, s.label)]
            st.markdown(svg_bars(amp.tolist(), colors, titles, height=80), unsafe_allow_html=True)
            lv = ["tidak ada", "ringan", "kuat"][int(cur.vibration_level)]
            st.markdown(f"<div class='sensorval'>{icon('door', 16)} Getar pintu <b>{lv}</b></div>",
                        unsafe_allow_html=True)
            v = s.tail(60)
            vr = v.vibration_raw if v.vibration_raw.notna().any() else v.vibration_level * 2000
            vcol = {0: rgba("#e8740c", .45), 1: "#e8740c", 2: "#b3420a"}
            vtitles = [f"{t:%H:%M:%S} · ADC {int(r) if pd.notna(r) else '-'} · level {int(l)}"
                       for t, r, l in zip(v.ts, v.vibration_raw, v.vibration_level)]
            st.markdown(svg_bars((vr / 4095).clip(0, 1).tolist(), [vcol[int(l)] for l in v.vibration_level],
                                 vtitles, symmetric=True, height=70, w=1000), unsafe_allow_html=True)
    st.write("")


def notify(e):
    """Peringatan kejadian baru: toast di layar + getar HP + notifikasi sistem (kalau diizinkan)."""
    darurat = e.label in sim.DARURAT
    title = f"DARURAT: {NAMES[e.label]}" if darurat else f"{NAMES[e.label]} terdeteksi"
    body = f"{e.ts:%H.%M.%S} · keyakinan {e.confidence:.0%}"
    st.toast(f"**{title}** · {body}", icon=":material/warning:" if darurat else ":material/notifications:")
    if e.label in INFO:  # info suara sekitar: cukup notifikasi kecil di layar, tanpa getar
        return
    pattern = "[600,200,600,200,600]" if darurat else "[200,100,200]"
    # Browser HP hanya mengizinkan getar dari bingkai yang pernah disentuh pengguna. Bingkai ini baru dibuat,
    # jadi sinyalnya diteruskan lewat localStorage ke tombol "Aktifkan notifikasi & getar" (bingkai yang disentuh).
    components.html(f"""<script>
const P = window.parent;
try {{ localStorage.setItem('sb-alert', JSON.stringify({{id: {json.dumps(str(e.event_id))}, p: {pattern}, t: Date.now()}})); }} catch (e) {{}}
try {{ P.navigator.vibrate && P.navigator.vibrate({pattern}); }} catch (e) {{}}
try {{ if (P.Notification && P.Notification.permission === 'granted')
  new P.Notification({json.dumps(title)}, {{body: {json.dumps(body)}, tag: {json.dumps(str(e.event_id))},
                      requireInteraction: {str(darurat).lower()}}}); }} catch (e) {{}}
</script>""", height=0)


# ---------------------------------------------------------------- asisten
def assistant_panel():
    api_key = get_secret("GEMINI_API_KEY")
    models = [m for m in [get_secret("GEMINI_MODEL")] if m] + assistant.DEFAULT_MODELS
    panel_title("Asisten (Gemini)", "spark")
    b1, b2, b3, _ = st.columns([1.2, 1.4, 1, 1.4])
    act_sum = b1.button("Ringkasan hari ini", icon=":material/summarize:", use_container_width=True)
    act_exp = b2.button("Jelaskan prediksi terakhir", icon=":material/search:", use_container_width=True)
    use_llm = b3.toggle("Pakai Gemini", value=bool(api_key), disabled=not api_key,
                        help="Isi GEMINI_API_KEY di .streamlit/secrets.toml (lihat secrets.toml.example). "
                             "Tanpa key, asisten menjawab dengan penjelasan lokal.")

    chat_box = st.container(height=420, key="panel_chat", autoscroll=True)  # diisi setelah input diproses
    question = st.chat_input("Tanyakan tentang kejadian hari ini, misalnya jam berapa paling sering ada tamu?")
    st.markdown(f"<div class='disc'>{icon('alert', 16, '#a8740b')}<span>{assistant.DISCLAIMER}</span></div>",
                unsafe_allow_html=True)

    task, q = (("ringkasan", None) if act_sum else ("jelaskan", None) if act_exp
               else ("tanya", question) if question else (None, None))
    if task:
        now = datetime.now()
        ctx = assistant.build_context(db.load_events(con), db.load_sensor(con, 24 * 3600), db.load_nodes(con),
                                      model_info.load(), now.date(),
                                      "simulasi" if mode == "Simulasi" else "hardware", now=now)
        answer, engine = None, "lokal"
        if use_llm and api_key:
            try:
                with st.spinner("Meminta jawaban ke Gemini..."):
                    answer, engine = assistant.ask_gemini(assistant.build_prompt(task, ctx, q), api_key, models)
            except assistant.LLMUnavailable as e:
                st.toast(f"Gemini tidak bisa dipakai: {e}. Memakai jawaban lokal.", icon=":material/warning:")
                engine = f"lokal · Gemini gagal: {e}"
        if answer is None:
            answer = assistant.local_answer(task, ctx)
        db.log_llm(con, task, q, answer, engine, now.isoformat(timespec="seconds"))
        st.session_state.llm_ctx = ctx

    USER_TEXT = {"ringkasan": "Ringkasan hari ini", "jelaskan": "Jelaskan prediksi terakhir"}
    hist = db.load_llm_log(con, 30).iloc[::-1]
    with chat_box:
        if hist.empty:
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                st.markdown("Halo! Saya bisa merangkum kejadian hari ini, menjelaskan prediksi terakhir, "
                            "atau menjawab pertanyaan tentang log rumah Anda. Saya hanya memakai data yang "
                            "tercatat di dasbor.")
        for h in hist.itertuples():
            with st.chat_message("user", avatar=":material/person:"):
                st.markdown(h.question or USER_TEXT.get(h.mode, h.mode))
                st.caption(f"{h.ts:%d/%m/%Y %H.%M.%S}")
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                st.markdown(h.answer)
                eng = ("Lokal" if h.engine == "lokal" else
                       f"Lokal ({h.engine[8:]})" if h.engine.startswith("lokal · ") else f"Gemini · {h.engine}")
                st.caption(f"{h.ts:%d/%m/%Y %H.%M.%S} · {eng}")

    if not hist.empty:
        c1, c2, c3 = st.columns([2, 1, 1])
        if IS_ADMIN and "llm_ctx" in st.session_state:
            with c1.expander("Konteks yang dikirim ke Gemini"):
                st.json(st.session_state.llm_ctx, expanded=1)
        c2.download_button("Unduh riwayat chat", db.load_llm_log(con, 1000).to_csv(index=False),
                           "riwayat_asisten.csv", "text/csv", icon=":material/download:", use_container_width=True)
        if c3.button("Hapus riwayat", icon=":material/delete:", use_container_width=True):
            con.execute("DELETE FROM llm_log"); con.commit()
            st.session_state.pop("llm_ctx", None)
            st.rerun()


# ---------------------------------------------------------------- tab
tab_names = [":material/sensors: Pemantauan", ":material/bar_chart: Riwayat"]
if IS_ADMIN:
    tab_names += [":material/memory: Metrik Model", ":material/label: Pelabelan Dataset"]
tabs = st.tabs(tab_names)
tab_live, tab_hist = tabs[0], tabs[1]

# ---------------------------------------------------------------- PEMANTAUAN
with tab_live:
    @st.fragment(run_every=1)
    def live():
        if mode == "Simulasi":
            sim_tick()
        df = db.load_events(con)
        nodes = db.load_nodes(con)
        now = datetime.now()

        # notifikasi untuk kejadian baru (bukan yang disaring)
        shown = df[df.status != "filtered"] if not df.empty else df
        if len(shown):
            newest = shown.iloc[-1]
            key = f"{newest.node}:{newest.event_id}"
            if "seen_event" not in st.session_state:
                st.session_state.seen_event = key          # saat baru masuk: jangan bunyikan yang lama
            elif st.session_state.seen_event != key:
                st.session_state.seen_event = key
                notify(newest)

        esc = df[df.status == "escalating"] if not df.empty else df   # tampil sampai push button ditekan
        recent = (df[(df.ts > now - timedelta(seconds=30)) & (df.status == "notified") & ~df.label.isin(INFO)]
                  if not df.empty else df)
        focus = None
        if len(esc):
            focus = e = esc.iloc[-1]; color = COLORS[e.label]
            ic, title = "alert", f"DARURAT: {NAMES[e.label]}"
            sub = f"Sejak {e.ts:%H.%M.%S} · keyakinan {e.confidence:.0%} · menunggu konfirmasi"
        elif len(recent) and recent.iloc[-1].label != "background_noise":
            focus = e = recent.iloc[-1]; color = COLORS[e.label]
            ic, title = LABEL_INFO[e.label][1], f"{NAMES[e.label]} terdeteksi"
            sub = f"{e.ts:%H.%M.%S} · keyakinan {e.confidence:.0%} · getar pintu level {e.vibration_level}"
        else:
            color, ic, title, sub = AMAN_COLOR, "check", "Status aman", "Tidak ada kejadian dalam 30 detik terakhir"
        st.markdown(f'<div class="statuscard" style="background:linear-gradient(120deg,{color},{darker(color)})">'
                    f'<div class="ic">{icon(ic, 30, "#fff")}</div><div><h1>{title}</h1><p>{sub}</p></div></div>',
                    unsafe_allow_html=True)

        today = df[df.ts.dt.date == now.date()] if not df.empty else df
        rt = today.response_s.dropna()
        tiles([
            ("Kejadian hari ini", len(today[today.status != "filtered"]), "blue", ""),
            ("Tamu", int(((today.label == "tamu") & (today.status != "filtered")).sum()), "amber", ""),
            ("Darurat", int(today.label.isin(sim.DARURAT).sum()), "red", ""),
            ("Alarm palsu tersaring", int((today.status == "filtered").sum()), "grey",
             "Suara tamu tanpa getaran pintu (kemungkinan suara TV/HP)"),
            ("Rata-rata waktu respons", f"{rt.mean():.1f} dtk".replace(".", ",") if len(rt) else "–", "purple", ""),
        ])
        sensor_panel(df, now)

        left, right = st.columns([3, 2], gap="medium")
        with left:
            panel_title("Kejadian terbaru")
            rows = []
            for r in df.tail(10).iloc[::-1].itertuples():
                pl, pc = PILL.get(r.status, (r.status, "#6b7280"))
                act = ACTION_ID.get(r.action, "")
                rows.append(
                    f"<tr><td>{r.ts:%d/%m %H.%M}</td><td>{pill(NAMES[r.label], COLORS[r.label])}</td>"
                    f"<td>{r.confidence:.0%}</td><td>{r.vibration_level}</td><td>{pill(pl, pc)}</td>"
                    f"<td class='aksi' title='{act}'>{act}</td></tr>")
            st.markdown("<div class='tblwrap'><table class='sbtable live'><colgroup><col style='width:16%'>"
                        "<col style='width:19%'><col style='width:13%'><col style='width:8%'><col style='width:19%'>"
                        "<col style='width:25%'></colgroup><tr><th>Waktu</th><th>Suara</th><th>Keyakinan</th>"
                        "<th>Getar</th><th>Status</th><th>Aksi</th></tr>" + "".join(rows) + "</table></div>",
                        unsafe_allow_html=True)
        with right:
            g = focus if focus is not None else (df.iloc[-1] if not df.empty else None)
            st.markdown(f"<style>.st-key-gaugepanel{{background:linear-gradient(180deg,{rgba(color, .13)},"
                        f"{rgba(color, .04)});border:1px solid {rgba(color, .35)};border-radius:14px;"
                        f"padding:16px 18px;transition:background .4s}}</style>", unsafe_allow_html=True)
            with st.container(key="gaugepanel"):
                panel_title("Keyakinan prediksi terakhir")
                if g is not None:
                    thr = THRESHOLD[g.label]
                    low = g.confidence < thr
                    bar = rgba(color, .35) if low else color   # pudar = model kurang yakin
                    fig = go.Figure(go.Indicator(
                        mode="gauge+number", value=g.confidence * 100,
                        number={"suffix": "%", "font": {"family": "Plus Jakarta Sans, sans-serif",
                                                        "weight": 800, "size": 52, "color": "#fff" if DARK else "#14171f"}},
                        title={"text": NAMES[g.label], "font": {"size": 20, "color": T["tx"]}},
                        gauge={"axis": {"range": [0, 100], "tickcolor": "#9aa0a6", "tickvals": [0, 20, 40, 60, 80, 100]},
                               "bar": {"color": bar, "thickness": 0.32},
                               "bgcolor": "rgba(255,255,255,.05)" if DARK else "rgba(255,255,255,.85)", "borderwidth": 1,
                               "bordercolor": rgba(color, .3),
                               "threshold": {"line": {"color": darker(color, .6), "width": 3},
                                             "thickness": 0.9, "value": thr * 100}}))
                    fig.update_layout(height=250, margin=dict(t=50, b=10, l=30, r=30),
                                      paper_bgcolor="rgba(0,0,0,0)")
                    st.plotly_chart(fig, use_container_width=True, theme=None, config={"displayModeBar": False})
                    if low:
                        st.markdown(f'<p class="lowconf" style="color:{lighter(color, .45) if DARK else darker(color, .7)}">'
                                    f'Di bawah ambang {thr:.0%}: model kurang yakin</p>', unsafe_allow_html=True)
                else:
                    st.markdown("Belum ada prediksi.")
            st.write("")
            with st.container(key="nodepanel"):
                panel_title("Status perangkat")
                n1 = nodes[nodes.node.isin(NODE_NAMES)] if not nodes.empty else nodes
                if n1.empty:
                    st.markdown("Perangkat belum melapor.")
                for h in n1.itertuples():
                    age = (now - h.last_seen.to_pydatetime()).total_seconds() if pd.notna(h.last_seen) else 1e9
                    ok = h.online == 1 and age < 30   # heartbeat tiap 10 dtk, toleransi 3x
                    why = ("terhubung" if ok else "terputus" if h.online == 0
                           else f"tidak ada kabar {int(age)} dtk")
                    rssi = f" · RSSI {int(h.rssi)} dBm" if ok and pd.notna(h.rssi) else ""
                    st.markdown(f'<div style="margin:6px 0"><span class="dot" style="background:'
                                f'{"#22a06b" if ok else "#d62a2a"}"></span><b>{NODE_NAMES.get(h.node, h.node)}</b>'
                                f' · {why}{rssi}</div>', unsafe_allow_html=True)
    live()
    st.write("")
    assistant_panel()

# ---------------------------------------------------------------- RIWAYAT
with tab_hist:
    df = db.load_events(con)
    if df.empty:
        st.info("Belum ada data.")
    else:
        top_l, top_r = st.columns([3, 1.2])
        with top_l:
            st.markdown("<h3 style='margin:0 0 6px'>Riwayat kejadian</h3>", unsafe_allow_html=True)
            chosen = st.pills("Kelas", CLASSES, selection_mode="multi", default=CLASSES, format_func=NAMES.get,
                              key="filter_kelas", label_visibility="collapsed")
        with top_r:
            days = st.slider("Rentang hari terakhir", 1, 7, 7)
        d = df[(df.ts > datetime.now() - timedelta(days=days)) & df.label.isin(chosen or [])].copy()
        if not chosen:
            st.info("Pilih minimal satu kelas.")
        else:
            d["Kelas"] = d.label.map(NAMES)
            cmap = {NAMES[k]: v for k, v in COLORS.items()}
            order = {"Kelas": [NAMES[k] for k in CLASSES]}
            valid = d[d.status != "filtered"]
            tamu = valid[valid.label == "tamu"]
            dibalas = tamu.action.isin(["reply_1", "reply_2"]).mean() if len(tamu) else None
            tiles([
                ("Total kejadian", len(valid), "blue", ""),
                ("Tamu", len(tamu), "amber", ""),
                ("Darurat", int(valid.label.isin(sim.DARURAT).sum()), "red", ""),
                ("Alarm palsu tersaring", int((d.status == "filtered").sum()), "grey", ""),
                ("Tamu yang dibalas", f"{dibalas:.0%}" if dibalas is not None else "–", "purple", ""),
            ])

            with st.container(key="panel_perhari"):
                panel_title("Kejadian per hari per kelas")
                per_day = valid.groupby([valid.ts.dt.date, "Kelas"]).size().reset_index(name="Jumlah")
                per_day.columns = ["Tanggal", "Kelas", "Jumlah"]
                fig = px.bar(per_day, x="Tanggal", y="Jumlah", color="Kelas", color_discrete_map=cmap,
                             category_orders=order)
                fig.update_layout(legend=dict(orientation="h", y=1.12, x=0), xaxis_title=None,
                                  xaxis=dict(tickformat="%d/%m", dtick=86400000))
                chart(fig, 330)

            st.write("")
            a, b = st.columns(2, gap="medium")
            with a:
                with st.container(key="panel_perjam"):
                    panel_title("Frekuensi kejadian per jam")
                    per_hour = valid.groupby([valid.ts.dt.hour, "Kelas"]).size().reset_index(name="Jumlah")
                    per_hour.columns = ["Jam", "Kelas", "Jumlah"]
                    fig = px.bar(per_hour, x="Jam", y="Jumlah", color="Kelas", color_discrete_map=cmap,
                                 category_orders=order)
                    fig.update_layout(showlegend=False, xaxis=dict(dtick=2, range=[-0.5, 23.5]))
                    chart(fig, 300)
            with b:
                with st.container(key="panel_respons"):
                    panel_title("Waktu respons pengguna")
                    r = d.dropna(subset=["response_s"]).sort_values("ts")
                    if r.empty:
                        st.markdown("Belum ada kejadian yang dibalas atau dikonfirmasi.")
                    else:
                        fig = px.line(r, x="ts", y="response_s", color="Kelas", color_discrete_map=cmap,
                                      markers=True, category_orders=order,
                                      labels={"ts": "", "response_s": "detik"})
                        fig.update_traces(line=dict(width=2), marker=dict(size=5))
                        fig.update_layout(legend=dict(orientation="h", y=1.14, x=0),
                                          xaxis=dict(tickformat="%d/%m"))
                        chart(fig, 300)

            st.write("")
            with st.container(key="panel_log"):
                panel_title("Log lengkap")
                log = d.iloc[::-1].copy()
                out = pd.DataFrame({
                    "Waktu": log.ts.dt.strftime("%d/%m/%Y %H.%M.%S"),
                    "Suara": log.label.map(NAMES),
                    "Keyakinan": log.confidence,
                    "Getar": log.vibration_level,
                    "Status": log.status.map(lambda s: PILL.get(s, (s,))[0]),
                    "Aksi": log.action.map(ACTION_ID).fillna(""),
                    "Respons (dtk)": log.response_s,
                    "Latensi (ms)": log.latency_ms,
                })
                st.dataframe(out, hide_index=True, use_container_width=True, height=320,
                             column_config={"Keyakinan": st.column_config.ProgressColumn(
                                 "Keyakinan", format="percent", min_value=0, max_value=1)})
                st.download_button("Unduh log CSV", d.drop(columns=["Kelas"]).to_csv(index=False),
                                   "log_soundbridge.csv", "text/csv", icon=":material/download:")

# ---------------------------------------------------------------- METRIK (admin)
if IS_ADMIN:
    with tabs[2]:
        META = model_info.load()
        if META is None:
            st.info("Belum ada model_metadata.json dari tim ML di folder dasbor.")
        else:
            mnames = list(META["models"])
            top_l, top_r = st.columns([3, 2])
            with top_l:
                st.markdown("<h3 style='margin:0'>Evaluasi model</h3>", unsafe_allow_html=True)
            with top_r:
                sel = st.selectbox("Model", mnames, label_visibility="collapsed")
            m = META["models"][sel]

            def pct(k):
                return f"{m[k]:.1%}".replace(".", ",") if m.get(k) is not None else "–"

            gap = m.get("overfit_gap")
            tiles([
                ("Akurasi uji", pct("test_acc"), "blue", "Akurasi pada data uji"),
                ("Macro F1", pct("macro_f1"), "green", "Rata-rata F1 semua kelas"),
                ("Akurasi latih", pct("train_acc"), "purple", "Akurasi pada data latih"),
                ("Selisih latih–uji", f"{gap * 100:.1f} poin".replace(".", ",") if gap is not None else "–",
                 "red" if gap is not None and gap > 0.10 else "grey", "Akurasi latih dikurangi akurasi uji"),
            ])

            # kelas model lama (ketukan_normal, bel_panggilan) ditampilkan sebagai Tamu
            out_classes = list(dict.fromkeys(db.OLD_LABELS.get(c, c) for c in META["classes"])) or list(LABEL_INFO)
            names = [NAMES[db.OLD_LABELS.get(c, c)] for c in META["classes"]]
            a, b = st.columns([3, 2], gap="medium")
            with a:
                with st.container(key="panel_compare_chart"):
                    panel_title("Perbandingan model")
                    rows = [{"Model": n, "Metrik": lbl, "Nilai": v[k]}
                            for n, v in META["models"].items()
                            for k, lbl in [("train_acc", "Akurasi latih"), ("test_acc", "Akurasi uji"),
                                           ("macro_f1", "Macro F1")] if v.get(k) is not None]
                    fig = px.bar(pd.DataFrame(rows), x="Model", y="Nilai", color="Metrik", barmode="group",
                                 text_auto=".0%", color_discrete_map={"Akurasi latih": "#b9a3ec",
                                                                      "Akurasi uji": TILE_COLORS["blue"],
                                                                      "Macro F1": TILE_COLORS["green"]})
                    fig.update_layout(legend=dict(orientation="h", y=1.14, x=0), xaxis_title=None,
                                      yaxis=dict(tickformat=".0%", range=[0, 1.08], title=None))
                    fig.update_traces(textposition="outside", cliponaxis=False)
                    chart(fig, 330)
            with b:
                with st.container(key="panel_features"):
                    panel_title("Input model")
                    chips = "".join(f"<span class='chip'>{f}</span>" for f in META["feature_columns"]) or "–"
                    st.markdown(f"<div style='margin:6px 0 14px'>{chips}</div>", unsafe_allow_html=True)
                    panel_title("Kelas keluaran")
                    st.markdown("".join(f"<div style='margin:6px 0'>{pill(NAMES[c], COLORS[c])}</div>"
                                        for c in out_classes), unsafe_allow_html=True)

            st.write("")
            with st.container(key="panel_compare"):
                panel_title("Tabel perbandingan")
                keys = [k for k in ["train_acc", "test_acc", "macro_f1", "overfit_gap"]
                        if any(v.get(k) is not None for v in META["models"].values())]
                hdr = {"train_acc": "Akurasi latih", "test_acc": "Akurasi uji", "macro_f1": "Macro F1",
                       "overfit_gap": "Selisih"}
                best = {k: (min if k == "overfit_gap" else max)(v[k] for v in META["models"].values()
                                                                if v.get(k) is not None) for k in keys}
                rows = [[name + (" &nbsp;" + pill("terbaik", "#1baf6a") if name == META["best_model"] else "")]
                        + ["–" if v.get(k) is None else
                           (f"<b>{v[k]:.1%}</b>" if v[k] == best[k] else f"{v[k]:.1%}").replace(".", ",")
                           for k in keys] for name, v in META["models"].items()]
                html_table(["Model"] + [hdr[k] for k in keys], rows, [36] + [64 // len(keys)] * len(keys),
                           right=tuple(range(1, len(keys) + 1)))

            # Bagian tambahan, hanya kalau tim ML menambahkannya ke model_metadata.json
            if m.get("confusion_matrix") or m.get("per_class"):
                st.write("")
                a, b = st.columns([3, 2], gap="medium")
                if m.get("confusion_matrix"):
                    with a:
                        with st.container(key="panel_cm"):
                            panel_title("Matriks kebingungan (confusion matrix)")
                            fig = px.imshow(m["confusion_matrix"], x=names, y=names, text_auto=True,
                                            color_continuous_scale=[[0, T["card"] if DARK else "#f4f7fc"], [1, COLORS["tamu"]]],
                                            labels=dict(x="Prediksi", y="Label sebenarnya", color="Jumlah"))
                            fig.update_traces(textfont=dict(size=15, family="Plus Jakarta Sans, sans-serif"))
                            fig.update_layout(coloraxis_showscale=False)
                            chart(fig, 430)
                if m.get("per_class"):
                    with b:
                        with st.container(key="panel_perkelas"):
                            panel_title("Per kelas")
                            rows = [[pill(NAMES[db.OLD_LABELS.get(l, l)], COLORS[db.OLD_LABELS.get(l, l)])]
                                    + [f"{v.get(k, 0):.0%}" for k in ("precision", "recall", "f1")]
                                    for l, v in m["per_class"].items()]
                            html_table(["Kelas", "Presisi", "Recall", "F1"], rows, [46, 18, 18, 18],
                                       right=(1, 2, 3))


# ---------------------------------------------------------------- PELABELAN DATASET (admin)
if IS_ADMIN:
    with tabs[3]:
        st.markdown("<h3 style='margin:0 0 4px'>Pelabelan Dataset (Active Learning / Feedback Loop)</h3>",
                    unsafe_allow_html=True)
        st.markdown("Beri label sebenarnya pada fitur asli dari ESP32 1, lalu unduh CSV-nya untuk melatih ulang "
                    "model. Tebakan ESP32 2 diambil dari event yang `src`-nya sama dengan `id` fitur.")
        def quick_save(fid, label):
            """Dipanggil tombol label cepat; fid = baris yang tampil saat tombol diklik."""
            r = db.load_features_for_labeling(con, 300)
            r = r[r.id == fid]
            if r.empty:
                return
            r = r.iloc[0]
            db.save_feedback(con, [{"id": fid, **{c: r[c] for c in db.FEATURE_COLS},
                                    "predicted_label": r.predicted_label if pd.notna(r.predicted_label) else None,
                                    "label": label}], datetime.now().isoformat(timespec="seconds"))
            st.session_state.pop("label_editor", None)
            st.toast(f"{fid} dilabel {label}", icon=":material/check_circle:")

        def quick_skip(fid):
            st.session_state.setdefault("lab_skip", set()).add(fid)

        @st.fragment(run_every=2)
        def quick_label():
            """Label cepat: suara/getaran terbaru yang belum dilabel, cukup klik nama kelasnya."""
            pool = db.load_features_for_labeling(con, 200)
            skip = st.session_state.get("lab_skip", set())
            act = pool[pool.saved_label.isna() & ~pool.id.isin(skip)
                       & ((pool.vib_active == 1) | pool.predicted_label.notna() | (pool.sound_peak >= 320))]
            with st.container(key="panel_quick"):
                panel_title("Label cepat", "mic")
                if act.empty:
                    st.markdown("Belum ada suara atau getaran baru yang perlu dilabel. Panel ini terisi otomatis "
                                "begitu ESP32 1 menangkap suara atau getaran.")
                    return
                r = act.iloc[0]   # terbaru
                tebak = (f"tebakan ESP32 2: <b>{r.predicted_label}</b> ({r.confidence:.0%})"
                         if pd.notna(r.predicted_label) else "tidak ada tebakan ESP32 2")
                st.markdown(f"<div class='sensorval'>{r.ts:%H.%M.%S} · <b>{r.id}</b> · peak {r.sound_peak:.0f} · "
                            f"rms {r.sound_rms:.0f} · getar {'ya' if r.vib_active else 'tidak'} "
                            f"({int(r.vib_pulse_count)} pulsa) · {tebak}"
                            f"{f' · {len(act) - 1} suara lain belum dilabel' if len(act) > 1 else ''}</div>",
                            unsafe_allow_html=True)
                st.write("")
                cols = st.columns(4)
                for i, lab in enumerate(protocol.MODEL_LABELS):
                    cols[i % 4].button(lab, key=f"ql_{lab}", use_container_width=True,
                                       type="primary" if lab == r.predicted_label else "secondary",
                                       on_click=quick_save, args=(r.id, lab))
                st.button("Lewati suara ini", key="ql_skip", icon=":material/skip_next:",
                          on_click=quick_skip, args=(r.id,))

        quick_label()
        st.write("")

        def auto_save_label(key):
            # Dipanggil otomatis begitu admin memilih label di kolom actual_label.
            edits = st.session_state.get(key, {}).get("edited_rows", {})
            snap = st.session_state.get("lab_snap")
            if snap is None or snap[0] != key:
                return
            feats = snap[1]
            rows = []
            for idx, change in edits.items():
                lab = change.get("actual_label")
                if lab is None or int(idx) >= len(feats):
                    continue
                r = feats.iloc[int(idx)]
                rows.append({"id": r["id"], **{c: r[c] for c in db.FEATURE_COLS},
                             "predicted_label": r["predicted_label"] if pd.notna(r["predicted_label"]) else None,
                             "label": lab})
            if rows:
                db.save_feedback(con, rows, datetime.now().isoformat(timespec="seconds"))
                st.toast(f"Tersimpan: {rows[-1]['id']} = {rows[-1]['label']}", icon=":material/check_circle:")
            muat_ulang_tabel()

        def muat_ulang_tabel():
            # Ganti versi tabel: data dibaca ulang dan tabel mulai bersih lagi
            st.session_state.lab_ver = st.session_state.get("lab_ver", 0) + 1

        @st.fragment
        def label_table():
            f1, f2 = st.columns([2, 1])
            pilih = f1.radio("Tampilkan", ["Semua fitur, 50 baris terakhir", "Hanya yang ada getaran (vib_active = 1)"],
                             horizontal=True)
            f2.button("Muat data terbaru", icon=":material/refresh:", on_click=muat_ulang_tabel)
            # Tabel tidak bergerak sendiri supaya label tidak salah baris saat data baru masuk.
            # Tabel dibaca ulang setiap kali label tersimpan atau tombol "Muat data terbaru" diklik.
            key = f"label_editor_{st.session_state.get('lab_ver', 0)}_{'getar' if pilih.startswith('Hanya') else 'semua'}"
            snap = st.session_state.get("lab_snap")
            if snap is None or snap[0] != key:
                feats = db.load_features_for_labeling(con, 50, vib_only=pilih.startswith("Hanya"))
                st.session_state.lab_snap = (key, feats)
            else:
                feats = snap[1]
            if feats.empty:
                st.info("Belum ada data fitur dari ESP32 1 (topik soundbridge/node1/features).")
                return
            view = feats[["ts", "id", "sound_rms", "sound_peak", "vib_active", "vib_pulse_count",
                          "predicted_label", "confidence", "saved_label"]].rename(
                columns={"ts": "waktu", "saved_label": "actual_label"})
            st.data_editor(
                view, key=key, hide_index=True, use_container_width=True,
                on_change=auto_save_label, args=(key,),
                disabled=[c for c in view.columns if c != "actual_label"],
                column_config={
                    "waktu": st.column_config.DatetimeColumn("waktu", format="DD/MM HH:mm:ss"),
                    "confidence": st.column_config.NumberColumn("confidence", format="percent"),
                    "actual_label": st.column_config.SelectboxColumn(
                        "actual_label", options=list(protocol.MODEL_LABELS),
                        help="Pilih label sebenarnya, langsung tersimpan otomatis."),
                })

        label_table()

        st.write("")

        @st.fragment(run_every=5)
        def label_stats():
            fb = db.load_feedback(con)
            with st.container(key="panel_feedback"):
                panel_title("Statistik dataset tambahan", "act")
                if fb.empty:
                    st.markdown("Belum ada data yang dilabeli.")
                else:
                    withpred = fb[fb.predicted_label.notna()]
                    acc = (withpred.predicted_label == withpred.label).mean() if len(withpred) else None
                    tiles([("Sampel berlabel", len(fb), "blue", ""),
                           ("Punya tebakan ESP32 2", len(withpred), "purple", ""),
                           ("Akurasi lapangan", f"{acc:.0%}" if acc is not None else "–", "green",
                            "predicted_label == label, hanya baris yang punya tebakan ESP32 2")], cols=3)
                    counts = fb.label.value_counts()
                    rows = [[c, int(counts.get(c, 0)),
                             int(((withpred.label == c) & (withpred.predicted_label == c)).sum()),
                             int((withpred.label == c).sum())] for c in protocol.MODEL_LABELS]
                    html_table(["Kelas (label)", "Jumlah sampel", "Tebakan benar", "Punya tebakan"], rows,
                               [40, 20, 20, 20], right=(1, 2, 3))
                    st.markdown("Baris tanpa tebakan ESP32 2 (misalnya `background_noise` atau keyakinan di bawah "
                                "ambang) tetap masuk dataset, tapi tidak dihitung di akurasi lapangan.")
                st.download_button("Download dataset_feedback_real.csv", db.feedback_csv(con),
                                   "dataset_feedback_real.csv", "text/csv", icon=":material/download:",
                                   disabled=fb.empty)

        label_stats()

