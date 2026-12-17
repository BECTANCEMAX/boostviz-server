"""Découpe une compilation (une seule longue piste) en sons séparés pour la bibliothèque.

    python -m live.split_playlist "Playlist Werenoi.mp3" --artist Werenoi
    python -m live.split_playlist "Playlist Werenoi.mp3" --artist Werenoi --names "Titre 1, Titre 2, …"

* coupe aux silences entre les morceaux (et coupe en deux un segment anormalement long sur son
  silence le plus marqué) ;
* identifie chaque son en le comparant (corrélation audio) aux sons de la bibliothèque et aux clips :
  - déjà en bibliothèque → ignoré (pas de doublon) ;
  - reconnu grâce à un clip → enregistré sous le nom du clip (le clip passera en fond) ;
  - inconnu → enregistré dans library/a-nommer/ (non demandable) en attendant son titre,
    sauf si --names fournit les titres des inconnus dans l'ordre.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .config import ROOT, LiveConfig
from .library import VIDEO_EXT, Library


def silences(path: Path, noise_db=-45, min_d=0.3) -> list[tuple[float, float]]:
    out = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-af", f"silencedetect=noise={noise_db}dB:d={min_d}",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    return list(zip(st, en))


def duration(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(path)], capture_output=True, text=True).stdout)


def segments(path: Path, gap=1.0, max_len=300.0, min_len=45.0) -> list[tuple[float, float]]:
    sil = silences(path)
    total = duration(path)
    cuts = [(a, b) for a, b in sil if b - a >= gap]
    bounds, pos = [], 0.0
    for a, b in cuts:
        if a - pos >= 1:
            bounds.append((pos, a))
        pos = b
    if total - pos >= 1:
        bounds.append((pos, total))
    out = []
    for a, b in bounds:
        if b - a > max_len:  # deux sons enchaînés : coupe sur le silence court le plus long au milieu
            inner = [(x, y) for x, y in sil if a + 60 < x < b - 60 and y - x < gap]
            if inner:
                x, y = max(inner, key=lambda s: s[1] - s[0])
                out += [(a, x), (y, b)]
                continue
        out.append((a, b))
    return [(round(a, 2), round(b, 2)) for a, b in out if b - a >= min_len]


def _load8k(path: Path, start=0.0, dur=None) -> np.ndarray:
    """Décodage via ffmpeg (tous formats : mp3, m4a, flac, vidéo…) en mono 8 kHz."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start)}", "-i", str(path)]
    if dur:
        cmd += ["-t", f"{dur}"]
    cmd += ["-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def identify(path: Path, segs, refs: dict[str, Path], threshold=0.5) -> list[tuple[str | None, float]]:
    from scipy.signal import fftconvolve

    ref_audio = {k: _load8k(p) for k, p in refs.items()}
    res = []
    for a, b in segs:
        mid = (a + b) / 2
        ex = _load8k(path, mid - 10, 20)
        ex = (ex - ex.mean()) / (ex.std() + 1e-9)
        best, score = None, 0.0
        for k, r in ref_audio.items():
            if len(r) < len(ex):
                continue
            c = fftconvolve(r, ex[::-1], mode="valid")
            e = np.sqrt(fftconvolve(r ** 2, np.ones(len(ex)), mode="valid")) + 1e-9
            s = float(np.max(np.abs(c) / e) / np.sqrt(len(ex)))
            if s > score:
                best, score = k, s
        res.append((best if score >= threshold else None, round(score, 3)))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--artist", required=True)
    ap.add_argument("--names", help="titres des sons inconnus, dans l'ordre, séparés par des virgules")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = LiveConfig()
    lib = Library(cfg)
    lib.scan()
    libdir = cfg.library_dirs()[0]
    todo_dir = libdir / "a-nommer"
    segs = segments(args.file)
    print(f"{len(segs)} sons détectés dans {args.file.name}")

    # références : sons de la bibliothèque + clips (audio du clip)
    refs: dict[str, Path] = {}
    tmp = Path(tempfile.mkdtemp())
    for t in lib.all():
        refs["lib:" + t["id"]] = Path(t["path"])
    for d in cfg.library_dirs() + [ROOT / "clips"]:
        for v in (d.glob("*") if d.exists() else []):
            if v.suffix.lower() in VIDEO_EXT:
                w = tmp / (v.stem + ".wav")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(v), "-vn", "-ac", "1", "-ar", "8000", str(w)],
                               check=True)
                refs["clip:" + v.stem] = w
    ids = identify(args.file, segs, refs)
    names = [n.strip() for n in (args.names or "").split(",") if n.strip()]
    report, unknown_i = [], 0
    for i, ((a, b), (ref, score)) in enumerate(zip(segs, ids), 1):
        entry = {"n": i, "start": a, "end": b, "score": score}
        if ref and ref.startswith("lib:"):
            t = lib.get(ref[4:])
            already_full = t and not t.get("path", "").endswith(".m4a")  # vrai fichier audio déjà présent
            if already_full:
                entry.update(status="déjà en bibliothèque", title=f"{t['artist']} - {t['title']}")
                report.append(entry)
                continue
            # son connu seulement via l'audio d'un clip → on enregistre la version propre de la compilation
            dst = libdir / (Path(t["file"]).stem.replace("(Clip Officiel)", "").replace("(Clip officiel)", "").strip() + ".mp3")
        elif ref and ref.startswith("clip:"):
            owner = next((t for t in lib.all() if t.get("clip") and Path(t["clip"]).stem == ref[5:]
                          and not t["path"].endswith(".m4a")), None)
            if owner:  # le clip est déjà associé à un vrai fichier audio de la bibliothèque
                entry.update(status="déjà en bibliothèque", title=f"{owner['artist']} - {owner['title']}")
                report.append(entry)
                continue
            base = re.sub(r"\s*[\(\[]?\s*(clip|visuali[sz]er|official).*$", "", ref[5:], flags=re.I).strip()
            dst = libdir / (base + ".mp3")
        else:
            unknown_i += 1
            if unknown_i <= len(names):
                dst = libdir / f"{args.artist} - {names[unknown_i - 1]}.mp3"
            else:
                dst = todo_dir / f"{args.artist} - Inconnu {unknown_i:02d}.mp3"
        entry.update(status="ajouté", file=str(dst.relative_to(ROOT)))
        report.append(entry)
        if not args.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a}", "-to", f"{b}", "-i", str(args.file),
                            "-vn", "-c:a", "libmp3lame", "-q:a", "0", "-af", "afade=t=in:d=0.05",
                            "-metadata", f"artist={args.artist}", str(dst)], check=True)
    for e in report:
        mm = lambda s: f"{int(s // 60)}:{int(s % 60):02d}"  # noqa: E731
        print(f"  {e['n']:2d}. {mm(e['start'])}-{mm(e['end'])}  {e['status']:20s} {e.get('title') or e.get('file')}  (score {e['score']})")
    (cfg.cache_dir / "split_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
