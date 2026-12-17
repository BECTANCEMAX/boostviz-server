"""Benchmark des modèles de séparation (vitesse × qualité) sur TA machine.

    python -m live.bench_separation                  # modèles par défaut, 30 s de musique
    python -m live.bench_separation --models htdemucs htdemucs_ft --seconds 45 --device cuda

Qualité : faute de pistes « vérité terrain » (MUSDB18 non fournie), on fabrique un mélange à partir
de 4 pistes réelles déjà séparées de morceaux DIFFÉRENTS (voix de A, mélodie de B, basse de C,
batterie de D) : on connaît donc exactement chaque source et on mesure le SDR (dB, plus = mieux)
de ce que chaque modèle retrouve. Biais connu : ces pistes viennent elles-mêmes de htdemucs, ce qui
l'avantage légèrement ; les écarts entre modèles restent parlants. Vitesse : temps réel / durée.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import ROOT

STEMS = ("vocals", "other", "bass", "drums")


def sdr(ref: np.ndarray, est: np.ndarray) -> float:
    n = min(ref.shape[-1], est.shape[-1])
    ref, est = ref[..., :n], est[..., :n]
    num = np.sum(ref ** 2)
    den = np.sum((ref - est) ** 2) + 1e-9
    return float(10 * np.log10(num / den + 1e-12))


def build_mix(seconds: float, sr=44100):
    dirs = sorted(p for p in (ROOT / "work").glob("*/stems") if (p / "vocals.wav").exists())
    if len(dirs) < 4:
        raise SystemExit("Il faut au moins 4 morceaux déjà séparés dans work/*/stems")
    n = int(seconds * sr)
    refs = {}
    for k, stem in enumerate(STEMS):
        d = dirs[k * 3 % len(dirs)] if k else dirs[0]
        x, _ = sf.read(d / f"{stem}.wav", dtype="float32", always_2d=True)
        x = x.T
        start = x.shape[1] // 3
        seg = x[:, start:start + n]
        seg = seg / (np.sqrt(np.mean(seg ** 2)) + 1e-9) * 0.08     # niveaux comparables
        refs[stem] = seg
    mix = sum(refs.values())
    return mix.astype(np.float32), refs, [str(d.parent.name) for d in dirs[:4]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=["htdemucs", "htdemucs_ft", "hdemucs_mmi", "mdx_extra"])
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--precision", nargs="+", default=["fp32"], help="fp32 et/ou fp16 (carte NVIDIA)")
    args = ap.parse_args()

    import sys
    import tempfile

    sys.path.insert(0, str(ROOT))
    import torch

    from pipeline import separation

    device = separation.pick_device(args.device)
    gpu = torch.cuda.get_device_name(0) if device == "cuda" else None
    mix, refs, songs = build_mix(args.seconds)
    print(f"Mélange de test {args.seconds:.0f}s (voix/mélodie/basse/batterie de : {', '.join(songs)})")
    print(f"Appareil : {device.upper()}{' — ' + gpu if gpu else ''} · threads CPU : {torch.get_num_threads()}\n")
    rows = []
    for model in args.models:
        for prec in args.precision:
            if prec == "fp16" and device != "cuda":
                continue
            try:
                separation.load_model(model)  # téléchargement / chargement hors chrono
            except Exception as e:
                print(f"  {model}: indisponible ({e})")
                continue
            with tempfile.TemporaryDirectory() as td:
                if device == "cuda":
                    torch.cuda.synchronize()
                t0 = time.time()
                est = separation.separate(mix, 44100, Path(td), model, device, precision=prec)
                if device == "cuda":
                    torch.cuda.synchronize()
                dt = time.time() - t0
            scores = {s: round(sdr(refs[s], est[s]), 2) for s in STEMS}
            row = {"model": model, "precision": prec, "seconds": round(dt, 2),
                   "x_realtime": round(args.seconds / dt, 2), "sdr": scores,
                   "sdr_mean": round(float(np.mean(list(scores.values()))), 2)}
            rows.append(row)
            print(f"  {model:12s} {prec}  {dt:6.1f}s ({row['x_realtime']:5.2f}× temps réel)  SDR moyen {row['sdr_mean']:5.2f} dB  "
                  + " ".join(f"{k[:3]} {v:5.2f}" for k, v in scores.items()), flush=True)
    if rows:
        best_q = max(rows, key=lambda r: r["sdr_mean"])
        # compromis : meilleur SDR parmi les modèles au moins 2× plus rapides que le temps réel,
        # sinon le plus rapide à moins de 0,5 dB du meilleur
        fast = [r for r in rows if r["x_realtime"] >= 2] or rows
        trade = max(fast, key=lambda r: r["sdr_mean"] - 0.15 * max(0.0, 4 - r["x_realtime"]))
        print(f"\nMeilleure qualité : {best_q['model']} ({best_q['precision']}) · Meilleur compromis : {trade['model']} ({trade['precision']})")
        out = ROOT / "live_cache" / "bench_separation.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps({"device": device, "gpu": gpu, "seconds": args.seconds, "rows": rows,
                                   "best_quality": best_q, "best_tradeoff": trade}, indent=1), encoding="utf-8")
        print(f"Résultats : {out}")


if __name__ == "__main__":
    main()
