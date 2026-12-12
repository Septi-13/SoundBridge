"""Ekspor log ke CSV (untuk laporan / tabel pengujian).

    python export_csv.py                       # semua data -> folder export/
    python export_csv.py --since 2026-12-11    # mulai tanggal tertentu
"""
import argparse

import db

p = argparse.ArgumentParser()
p.add_argument("--db", default=str(db.DB_PATH))
p.add_argument("--out", default="export")
p.add_argument("--since", help="YYYY-MM-DD")
a = p.parse_args()
for f in db.export_csv(db.connect(a.db), a.out, a.since):
    print("ditulis:", f)
