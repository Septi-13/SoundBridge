"""Baca hasil training dari tim ML (model_metadata.json) untuk tab Metrik dan asisten.

File wajib berisi minimal (format dari notebook tim ML):
    best_model, dataset_source, total_samples, feature_columns, classes,
    all_models: [{model, train_acc, test_acc, macro_f1, overfit_gap}, ...]
Opsional per model (kalau ada, dashboard menampilkan bagian tambahan):
    precision, recall (macro), per_class: {kelas: {precision, recall, f1}},
    confusion_matrix: [[...]] dengan urutan baris/kolom = classes.
File .pkl model TIDAK dibaca dashboard (inferensi berjalan di ESP32).
"""
import json
from pathlib import Path

PATH = Path(__file__).parent / "model_metadata.json"


def load(path: Path = PATH) -> dict | None:
    """Metadata yang sudah dirapikan, atau None kalau file belum ada / rusak."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    models = raw.get("all_models") or ([raw["metrics"]] if raw.get("metrics") else [])
    models = [m for m in models if isinstance(m, dict) and m.get("model")]
    if not models:
        return None
    best = raw.get("best_model") or models[0]["model"]
    models.sort(key=lambda m: m["model"] != best)  # model terbaik di depan
    src = str(raw.get("dataset_source", ""))
    return {
        "best_model": best,
        "dataset_source": src or None,
        "dummy": bool(raw.get("dummy")) or "dummy" in src.lower(),
        "total_samples": raw.get("total_samples"),
        "feature_columns": raw.get("feature_columns") or [],
        "classes": raw.get("classes") or [],
        "models": {m["model"]: m for m in models},
    }


def summary(meta: dict | None) -> dict | None:
    """Ringkasan kecil untuk konteks LLM (tanpa angka yang tidak ada di file)."""
    if not meta:
        return None
    m = meta["models"][meta["best_model"]] if meta["best_model"] in meta["models"] else next(iter(meta["models"].values()))
    out = {"dataset_dummy": meta["dummy"], "dataset": meta["dataset_source"], "jumlah_sampel": meta["total_samples"],
           "model_dipakai": m["model"]}
    for k in ("train_acc", "test_acc", "macro_f1", "overfit_gap", "precision", "recall"):
        if m.get(k) is not None:
            out[k] = m[k]
    if m.get("per_class"):
        out["recall_per_kelas"] = {k: v.get("recall") for k, v in m["per_class"].items()}
    out["model_lain"] = {n: {"test_acc": v.get("test_acc"), "macro_f1": v.get("macro_f1")}
                         for n, v in meta["models"].items() if n != m["model"]}
    return out
