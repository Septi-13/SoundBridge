"""Login sederhana dua peran untuk demo: admin (semua tab) dan user/penghuni (tanpa tab Metrik).

Akun diambil dari .streamlit/secrets.toml (gitignored):

    [users.admin]
    password = "ganti-ini"
    role = "admin"

    [users.penghuni]
    password = "ganti-ini-juga"
    role = "user"

Kalau belum ada bagian [users], dipakai akun demo di DEFAULT_USERS. Ganti sebelum dipakai sungguhan.
"""
import hmac

DEFAULT_USERS = {"admin": {"password": "admin123", "role": "admin"},
                 "penghuni": {"password": "penghuni123", "role": "user"}}
ROLES = {"admin", "user"}


def load_users(secrets) -> tuple[dict, bool]:
    """(akun, apakah_akun_demo). secrets = st.secrets atau dict biasa."""
    try:
        raw = secrets.get("users") if secrets is not None else None
    except Exception:  # secrets.toml belum ada
        raw = None
    users = {}
    for name, u in dict(raw or {}).items():
        u = dict(u)
        if u.get("password") and u.get("role") in ROLES:
            users[str(name)] = {"password": str(u["password"]), "role": u["role"]}
    return (users, False) if users else (DEFAULT_USERS, True)


def check(users: dict, username: str, password: str) -> str | None:
    """Peran kalau nama dan kata sandi cocok, None kalau tidak."""
    u = users.get((username or "").strip())
    ok = hmac.compare_digest(str(password or "").encode(), (u or {"password": "\0"})["password"].encode())
    return u["role"] if u and ok else None
