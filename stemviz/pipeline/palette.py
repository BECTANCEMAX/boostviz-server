"""Palette de couleurs extraite de la pochette (pour colorer le visualiseur du son complet)."""
from __future__ import annotations

import colorsys
import subprocess
from pathlib import Path

import numpy as np


def _pixels(img: Path, size: int = 64) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(img), "-frames:v", "1", "-vf",
                          f"scale={size}:{size}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.float64) / 255.0


def _kmeans(x: np.ndarray, k: int, iters: int = 25) -> tuple[np.ndarray, np.ndarray]:
    # initialisation déterministe : quantiles de luminance
    lum = x @ np.array([0.299, 0.587, 0.114])
    order = np.argsort(lum)
    c = x[order[np.linspace(0, len(x) - 1, k).astype(int)]].copy()
    for _ in range(iters):
        lab = np.argmin(((x[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
        for i in range(k):
            if np.any(lab == i):
                c[i] = x[lab == i].mean(0)
    counts = np.bincount(lab, minlength=k) / len(x)
    return c, counts


def _hex(rgb) -> str:
    return "#" + "".join(f"{int(round(np.clip(v, 0, 1) * 255)):02X}" for v in rgb)


def _vivid(rgb, min_v=0.9, sat_boost=1.25):
    h, s, v = colorsys.rgb_to_hsv(*rgb)
    return colorsys.hsv_to_rgb(h, min(1.0, s * sat_boost), max(v, min_v))


def cover_palette(img: Path) -> dict:
    """Retourne {"colors": [3 couleurs hex vives], "mono": bool, "vivid": hex|None}."""
    px = _pixels(img)
    c, n = _kmeans(px, 6)
    hsv = np.array([colorsys.rgb_to_hsv(*col) for col in c])
    # pixels assez lumineux seulement (le noir ne sert pas à colorer des barres sur fond noir)
    useful = [(i, hsv[i, 1], hsv[i, 2], n[i]) for i in range(len(c)) if hsv[i, 2] > 0.18 and n[i] > 0.015]
    sat_w = sum(s * w for _, s, _, w in useful) / max(sum(w for *_, w in useful), 1e-9)
    if not useful or sat_w < 0.16:
        # pochette noir & blanc / désaturée → blanc lumineux
        return {"colors": ["#FFFFFF", "#E6E6E6", "#BFC4C8"], "mono": True, "vivid": None}
    # couleurs saturées triées par « présence × saturation »
    ranked = sorted(useful, key=lambda u: -(u[1] ** 1.2) * (u[3] ** 0.5))
    cols = [_vivid(c[i]) for i, s, *_ in ranked if s > 0.2][:3]
    while len(cols) < 3:
        cols.append((1.0, 1.0, 1.0))
    vivid = _hex(cols[0]) if ranked[0][1] > 0.35 else None
    return {"colors": [_hex(cols[0]), "#FFFFFF", _hex(cols[1])], "mono": False, "vivid": vivid}


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(p, cover_palette(Path(p)))
