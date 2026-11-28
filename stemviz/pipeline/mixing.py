"""Construction de la bande-son progressive (0/5 → 5/5) à partir des pistes séparées."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfiltfilt

from .analysis import Timeline

XFADE = 0.04       # fondu enchaîné entre étapes (s) — court pour que le changement tombe pile sur le temps
TAIL = 1.6         # fondu de sortie (s)
TARGET_LUFS = -13.0


def _ramp(n: int, idx: float, sr: int) -> np.ndarray:
    """Échelon lissé (0 → 1) centré sur l'échantillon idx."""
    t = (np.arange(n) - idx) / (XFADE * sr)
    return np.clip(0.5 + 0.5 * t, 0, 1) ** 1.0


def build_mix(stems: dict[str, np.ndarray], full: np.ndarray, sr: int, tl: Timeline,
              muffle_cutoff: float) -> np.ndarray:
    """Retourne (2, n) float32 : audio final du passage, transitions calées sur tl.transitions."""
    a = int(round(tl.start * sr))
    total = (tl.end - tl.start) + TAIL
    n = int(round(total * sr))
    cut = lambda x: _pad(x[:, a:a + n], n)  # noqa: E731
    voc, oth, bas, drm, mix = (cut(stems["vocals"]), cut(stems["other"]), cut(stems["bass"]),
                               cut(stems["drums"]), cut(full))

    sos = butter(4, muffle_cutoff, btype="low", fs=sr, output="sos")
    muffled = sosfiltfilt(sos, voc, axis=1).astype(np.float32) * 1.6

    T = [t * sr for t in tl.transitions]  # 1/5, 2/5, 3/5, 4/5, 5/5
    s1, s2, s3, s4, s5 = (_ramp(n, t, sr) for t in T)
    out = (muffled * (1 - s1)
           + voc * (s1 - s5)
           + oth * (s2 - s5)
           + bas * (s3 - s5)
           + drm * (s4 - s5)
           + mix * s5)

    # fondus d'entrée / sortie
    fade_in = np.clip(np.arange(n) / (0.05 * sr), 0, 1)
    tail_start = (tl.end - tl.start) * sr
    fade_out = np.clip(1 - (np.arange(n) - tail_start) / (TAIL * sr), 0, 1) ** 2
    out *= fade_in * fade_out

    return _master(out, sr)


def _pad(x: np.ndarray, n: int) -> np.ndarray:
    if x.shape[1] >= n:
        return x
    return np.pad(x, ((0, 0), (0, n - x.shape[1])))


def _master(x: np.ndarray, sr: int) -> np.ndarray:
    try:
        import pyloudnorm as pyln

        loud = pyln.Meter(sr).integrated_loudness(x.T)
        gain = 10 ** ((TARGET_LUFS - loud) / 20) if np.isfinite(loud) else 1.0
    except Exception:  # pragma: no cover - repli simple
        rms = np.sqrt(np.mean(x ** 2)) + 1e-9
        gain = 0.2 / rms
    x = x * min(gain, 8.0)
    # limiteur doux au-dessus de -1 dBFS
    thr = 0.89
    over = np.abs(x) > thr
    x[over] = np.sign(x[over]) * (thr + (1 - thr) * np.tanh((np.abs(x[over]) - thr) / (1 - thr)))
    return x.astype(np.float32)


def build_full(full: np.ndarray, sr: int, tl: Timeline) -> np.ndarray:
    """Template 2 : le morceau original sur le passage choisi, fondus d'entrée / sortie."""
    a = int(round(tl.start * sr))
    n = int(round(((tl.end - tl.start) + TAIL) * sr))
    out = _pad(full[:, a:a + n], n).copy()
    fade_in = np.clip(np.arange(n) / (0.06 * sr), 0, 1)
    tail_start = (tl.end - tl.start) * sr
    fade_out = np.clip(1 - (np.arange(n) - tail_start) / (TAIL * sr), 0, 1) ** 2
    out *= fade_in * fade_out
    return _master(out, sr)


def build_breaker(full: np.ndarray, sr: int, tl: Timeline, outside: list[list[float]],
                  cutoff: float) -> np.ndarray:
    """Template 2 : son étouffé (passe-bas) quand la balle est dans le rond, son plein dehors."""
    a = int(round(tl.start * sr))
    n = int(round(((tl.end - tl.start) + TAIL) * sr))
    x = _pad(full[:, a:a + n], n).copy()
    sos = butter(4, cutoff, btype="low", fs=sr, output="sos")
    muffled = sosfiltfilt(sos, x, axis=1).astype(np.float32) * 1.5
    g = np.zeros(n, np.float32)
    for t0, t1 in outside:
        g = np.maximum(g, _ramp(n, t0 * sr, sr) * (1 - _ramp(n, t1 * sr, sr)))
    out = muffled * (1 - g) + x * g
    fade_in = np.clip(np.arange(n) / (0.06 * sr), 0, 1)
    tail_start = (tl.end - tl.start) * sr
    fade_out = np.clip(1 - (np.arange(n) - tail_start) / (TAIL * sr), 0, 1) ** 2
    out *= fade_in * fade_out
    return _master(out, sr)
