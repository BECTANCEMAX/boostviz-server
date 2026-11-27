"""Analyse musicale : BPM, temps forts, premiers temps de mesure, choix du passage."""
from __future__ import annotations

from dataclasses import dataclass, field

import librosa
import numpy as np

ENV_RATE = 20  # Hz — résolution des enveloppes d'énergie utilisées pour le choix du passage


@dataclass
class Timeline:
    tempo: float
    bar: float                      # durée d'une mesure (s)
    start: float                    # début du passage dans le morceau (s)
    drop: float                     # instant du « SON COMPLET » dans le morceau (s)
    end: float                      # fin du passage (avant fondu) (s)
    transitions: list[float]        # 5 instants (s, relatifs au début) : 1/5 … 5/5
    beats: list[float] = field(default_factory=list)      # temps (relatifs)
    downbeats: list[float] = field(default_factory=list)  # 1ers temps (relatifs)
    score: float = 0.0


def _env(x: np.ndarray, sr: int) -> np.ndarray:
    hop = sr // ENV_RATE
    return librosa.feature.rms(y=x, frame_length=hop * 2, hop_length=hop, center=True)[0]


def _mean(env: np.ndarray, a: float, b: float) -> float:
    i, j = int(max(a, 0) * ENV_RATE), int(max(b, 0) * ENV_RATE)
    seg = env[i:max(j, i + 1)]
    return float(seg.mean()) if seg.size else 0.0


def _presence(env: np.ndarray, a: float, b: float, thr: float) -> float:
    i, j = int(max(a, 0) * ENV_RATE), int(max(b, 0) * ENV_RATE)
    seg = env[i:max(j, i + 1)]
    return float((seg > thr).mean()) if seg.size else 0.0


def beat_grid(mix_mono: np.ndarray, sr: int, low_mono: np.ndarray | None = None):
    """Retourne (tempo, beats[s], downbeats[s])."""
    onset = librosa.onset.onset_strength(y=mix_mono, sr=sr, hop_length=512, aggregate=np.median)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=512,
                                           units="time", tightness=120)
    tempo = float(np.atleast_1d(tempo)[0])
    # Tempos « rap / trap » souvent détectés en double : ramène dans 70–160 BPM
    while tempo > 165:
        tempo /= 2
        beats = beats[::2]
    beats = np.asarray(beats)
    # Tempo « half-time » (trap/drill ~70 BPM) : on double la grille pour des mesures ~2 s
    while tempo < 88 and len(beats) > 1:
        tempo *= 2
        mids = (beats[:-1] + beats[1:]) / 2
        beats = np.sort(np.concatenate([beats, mids]))
    if len(beats) < 16:
        raise RuntimeError("pas assez de temps détectés — morceau trop court ou sans rythme ?")

    # Phase du 1er temps : énergie grave (basse + kick) la plus forte sur les temps 1
    src = low_mono if low_mono is not None else librosa.effects.preemphasis(mix_mono, coef=-0.97)
    lenv = _env(src, sr)
    vals = np.array([_mean(lenv, b - 0.05, b + 0.12) for b in beats])
    phase = int(np.argmax([vals[p::4].mean() for p in range(4)]))
    return tempo, beats, beats[phase::4]


def choose_passage(cfg: dict, duration: float, sr: int, mix: np.ndarray,
                   stems: dict[str, np.ndarray], _grid=None) -> Timeline:
    """Choisit le drop (passage le plus « explosif » précédé de voix) et cale les étapes sur les mesures."""
    mono = lambda a: a.mean(0) if a.ndim == 2 else a  # noqa: E731
    mix_m = mono(mix)
    low = mono(stems["bass"]) + mono(stems["drums"])
    tempo, beats, downbeats = _grid if _grid else beat_grid(mix_m, sr, low)
    bar = float(np.median(np.diff(downbeats)))

    env = {k: _env(mono(v), sr) for k, v in stems.items()}
    env["mix"] = _env(mix_m, sr)
    p90 = {k: np.percentile(v, 90) + 1e-9 for k, v in env.items()}

    # ─── nombre de mesures par étape ───
    n_pre = max(5, int(round(cfg["pre_drop_duration"] / bar)))
    weights = np.array([0.75, 1.0, 1.05, 1.0, 1.1])
    raw = weights / weights.sum() * n_pre
    bars = np.maximum(1, np.floor(raw)).astype(int)
    for i in np.argsort(-(raw - np.floor(raw))):
        if bars.sum() >= n_pre:
            break
        bars[i] += 1
    while bars.sum() > n_pre:
        bars[np.argmax(bars)] -= 1
    n_post = max(1, int(np.ceil(cfg["post_drop_min"] / bar)))
    while n_pre * bar + n_post * bar < cfg["target_duration"] - bar * 0.5:
        n_post += 1

    db = list(downbeats)
    cands = range(n_pre, len(db) - n_post) if cfg.get("drop_time") is None else \
        [int(np.argmin(np.abs(downbeats - float(cfg["drop_time"]))))]

    best, best_score = None, -1.0
    for j in cands:
        if j < n_pre or j + n_post >= len(db):
            continue
        d = db[j]
        start = db[j - n_pre]
        cum = np.concatenate([[0], np.cumsum(bars)])
        st = [db[j - n_pre + c] for c in cum]  # début de chaque étape + drop
        post = _mean(env["mix"], d, d + 8)
        pre = _mean(env["mix"], d - 8, d)
        contrast = np.clip((post - pre) / (post + 1e-9), 0, 1)
        loud = post / p90["mix"]
        voc = _presence(env["vocals"], st[0], st[2], 0.3 * p90["vocals"])
        voc_all = _presence(env["vocals"], start, d, 0.3 * p90["vocals"])
        drums_pre = _presence(env["drums"], st[4], d, 0.3 * p90["drums"])
        drums_kick = np.clip((_mean(env["drums"], d, d + 4) - _mean(env["drums"], d - 4, d))
                             / (_mean(env["drums"], d, d + 4) + 1e-9), 0, 1)
        score = (loud * (1 + 1.5 * contrast + 0.7 * drums_kick)
                 * (0.15 + voc) * (0.6 + 0.4 * voc_all) * (0.7 + 0.3 * drums_pre)
                 * (1 - 0.2 * d / duration))
        if score > best_score:
            best, best_score = (j, st), score
    if best is None:
        raise RuntimeError("morceau trop court pour la durée demandée")

    j, st = best

    # ─── recalage : le drop doit tomber sur l'entrée réelle basse + batterie.
    # On teste les temps voisins (±2) ; si un autre temps marque mieux l'attaque,
    # on décale la phase des mesures et on recalcule tout autour de ce temps.
    if _grid is None:
        lowenv = env["bass"] / p90["bass"] + env["drums"] / p90["drums"]
        d = st[-1]
        bi = int(np.argmin(np.abs(beats - d)))

        def jump(b):
            return _mean(lowenv, b, b + 0.5) - _mean(lowenv, b - 0.5, b - 0.02)

        cand = [k for k in range(bi - 2, bi + 3) if 0 <= k < len(beats)]
        kbest = max(cand, key=lambda k: jump(beats[k]))
        if kbest != bi and jump(beats[kbest]) > 1.15 * jump(beats[bi]) + 0.05:
            new_db = beats[kbest % 4::4]
            print(f"  · drop recalé {d:.2f}s → {beats[kbest]:.2f}s (entrée basse/batterie)")
            sub = dict(cfg, drop_time=float(beats[kbest]))
            return choose_passage(sub, duration, sr, mix, stems, _grid=(tempo, beats, new_db))
    start, drop = st[0], st[-1]
    end = db[j + n_post]
    rel = lambda t: float(t - start)  # noqa: E731
    return Timeline(
        tempo=tempo, bar=bar, start=float(start), drop=float(drop), end=float(end),
        transitions=[rel(t) for t in st[1:]],
        beats=[rel(b) for b in beats if start - 0.01 <= b <= end + 2],
        downbeats=[rel(b) for b in downbeats if start - 0.01 <= b <= end + 2],
        score=float(best_score),
    )
