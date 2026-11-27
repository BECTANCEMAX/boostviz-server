"""Extraction des données audio-réactives image par image (énergies, spectre, attaques)."""
from __future__ import annotations

import librosa
import numpy as np

from .analysis import Timeline

N_BANDS = 64


def _smooth(x: np.ndarray, attack: float, release: float) -> np.ndarray:
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        k = attack if v > acc else release
        acc += (v - acc) * k
        y[i] = acc
    return y


def _rms(x: np.ndarray, hop: int, n: int) -> np.ndarray:
    r = librosa.feature.rms(y=x, frame_length=hop * 4, hop_length=hop, center=True)[0]
    return np.pad(r, (0, max(0, n - r.size)))[:n]


def _norm(x: np.ndarray, pct: float = 95) -> np.ndarray:
    ref = np.percentile(x, pct)
    return np.clip(x / (ref + 1e-9), 0, 1.6) if ref > 1e-6 else np.zeros_like(x)


def extract(out_audio: np.ndarray, stems_seg: dict[str, np.ndarray], sr: int, fps: int,
            n_frames: int, tl: Timeline) -> dict:
    hop = sr // fps if sr % fps == 0 else int(round(sr / fps))
    mono = out_audio.mean(0)

    # ── énergie de ce qu'on entend (pilote la vitesse de la balle, la pulsation des anneaux)
    level = _smooth(_norm(_rms(mono, hop, n_frames)), 0.5, 0.08)

    # ── bandes grave / médium / aigu du son entendu
    S = np.abs(librosa.stft(mono, n_fft=4096, hop_length=hop, center=True))[:, :n_frames]
    S = np.pad(S, ((0, 0), (0, max(0, n_frames - S.shape[1]))))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=4096)

    def band(lo, hi):
        m = (freqs >= lo) & (freqs < hi)
        return _smooth(_norm(S[m].mean(0)), 0.6, 0.12)

    low, mid, high = band(25, 160), band(160, 2500), band(2500, 14000)

    # ── spectre log pour le visualiseur radial
    edges = np.geomspace(35, 15000, N_BANDS + 1)
    spec = np.stack([S[(freqs >= edges[i]) & (freqs < edges[i + 1])].mean(0)
                     if np.any((freqs >= edges[i]) & (freqs < edges[i + 1]))
                     else S[np.argmin(np.abs(freqs - edges[i]))]
                     for i in range(N_BANDS)])
    db = librosa.amplitude_to_db(spec, ref=np.max)
    # pondération : remonte les aigus (spectre musical ~ -3 dB/oct)
    tilt = np.linspace(0, 18, N_BANDS)[:, None]
    db = db + tilt
    ref = np.percentile(db[:, int(tl.transitions[-1] * fps):], 99)
    spec_n = np.clip((db - (ref - 42)) / 42, 0, 1)
    spec_n = np.stack([_smooth(b, 0.7, 0.18) for b in spec_n])

    # ── énergie et attaques par piste
    stem_level, onsets = {}, {}
    for name, x in stems_seg.items():
        m = x.mean(0)
        stem_level[name] = _smooth(_norm(_rms(m, hop, n_frames)), 0.5, 0.1)
        env = librosa.onset.onset_strength(y=m, sr=sr, hop_length=hop)
        env = env / (np.percentile(env, 99) + 1e-9)
        fr = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=hop,
                                        backtrack=False, delta=0.12, wait=int(fps * 0.09))
        onsets[name] = [(int(f), float(min(env[f], 1.5))) for f in fr if f < n_frames]

    # ── coups de grosse caisse / caisse claire (batterie séparée, filtrée)
    from scipy.signal import butter, sosfiltfilt

    drums = stems_seg["drums"].mean(0)

    def hits(sig, delta, min_gap):
        env = librosa.onset.onset_strength(y=sig, sr=sr, hop_length=hop)
        env = env / (np.percentile(env, 99.5) + 1e-9)
        fr = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=hop, backtrack=False,
                                        delta=delta, wait=int(fps * min_gap))
        return [(int(f), float(min(env[f], 1.5))) for f in fr if f < n_frames and env[f] > 0.25]

    kick_sig = sosfiltfilt(butter(4, 140, btype="low", fs=sr, output="sos"), drums)
    snare_sig = sosfiltfilt(butter(4, [1500, 8000], btype="band", fs=sr, output="sos"), drums)
    kicks, snares = hits(kick_sig, 0.15, 0.12), hits(snare_sig, 0.2, 0.15)

    # temps / mesures en numéros d'image
    beat_frames = [int(round(b * fps)) for b in tl.beats if 0 <= b * fps < n_frames]
    down_frames = [int(round(b * fps)) for b in tl.downbeats if 0 <= b * fps < n_frames]

    q = lambda a: np.round(np.asarray(a) * 100).astype(int).tolist()  # noqa: E731
    return {
        "level": q(level), "low": q(low), "mid": q(mid), "high": q(high),
        "spectrum": np.round(spec_n.T * 100).astype(int).tolist(),  # [frame][band]
        "stems": {k: q(v) for k, v in stem_level.items()},
        "onsets": onsets, "kicks": kicks, "snares": snares, "beats": beat_frames, "downbeats": down_frames,
        "_level": level,  # brut (pour la physique, non exporté)
    }
