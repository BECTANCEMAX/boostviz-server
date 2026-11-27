"""Pochette du morceau : image fournie à côté de la musique, sinon pochette intégrée au fichier."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")


def _embedded_size(src: Path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                              "stream=width,height", "-of", "json", str(src)],
                             capture_output=True, text=True).stdout
        st = json.loads(out).get("streams", [])
        return (st[0]["width"], st[0]["height"]) if st else None
    except Exception:
        return None


def find_cover(src: Path, override: str | None = None) -> tuple[Path | None, str]:
    """Retourne (chemin image ou None, provenance). Ordre : --cover, image du même nom, cover.*, intégrée."""
    if override:
        p = Path(override)
        return (p, "option --cover") if p.exists() else (None, f"introuvable : {override}")
    for ext in IMG_EXT:
        for cand in (src.with_suffix(ext), src.with_suffix(ext.upper())):
            if cand.exists():
                return cand, f"fichier {cand.name}"
    size = _embedded_size(src)
    if size and min(size) >= 200 and max(size) / min(size) < 1.25:  # carré = vraie pochette (pas une miniature 16:9)
        return src, "pochette intégrée au fichier audio"
    return None, "aucune"


def export_cover(img: Path, dst: Path, size: int = 720):
    """Recadre au carré (centre) et exporte en PNG."""
    vf = f"crop='min(iw,ih)':'min(iw,ih)',scale={size}:{size}:flags=lanczos"
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(img), "-map", "0:v:0", "-frames:v", "1", "-vf", vf, str(dst)]
    subprocess.run(cmd, check=True)
