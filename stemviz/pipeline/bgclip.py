"""Clip vidéo en fond : recalage automatique sur la musique + préparation (9:16, flou léger)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np


def audio_offset(video: Path, song_wav: Path, probe_at: float = 60.0) -> float:
    """Décalage (s) tel que t_clip = t_morceau + offset, par corrélation d'un extrait de 10 s."""
    import librosa
    from scipy.signal import fftconvolve

    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "clip.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "8000",
                        "-ss", str(probe_at), "-t", "10", str(wav)], check=True)
        c, _ = librosa.load(wav, sr=8000)
    s, _ = librosa.load(song_wav, sr=8000, offset=max(0.0, probe_at - 40), duration=90)
    if len(c) < 8000 or len(s) < len(c):
        return 0.0
    x = fftconvolve(s, c[::-1], mode="valid")
    i = int(np.argmax(np.abs(x)))
    pos_in_song = max(0.0, probe_at - 40) + i / 8000
    return round(probe_at - pos_in_song, 3)


def prepare(video: Path, dst: Path, start: float, duration: float, width: int, height: int,
            blur: float = 2.0):
    """Extrait [start, start+duration] du clip, recadré plein cadre vertical, légèrement flouté."""
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=bicubic,"
          f"crop={width}:{height},eq=saturation=0.9:contrast=1.05,gblur=sigma={blur},fps=30")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, start):.3f}", "-i", str(video),
                    "-t", f"{duration:.3f}", "-an", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)], check=True)
