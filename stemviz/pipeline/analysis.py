"""Analyse musicale : BPM, temps forts, premiers temps de mesure, choix du passage."""
from __future__ import annotations

import itertools
import os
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

    # ─── longueurs d'étape (en mesures) ───
    n_pre = max(5, int(round(cfg["pre_drop_duration"] / bar)))
    weights = np.array([0.75, 1.0, 1.05, 1.0, 1.1])
    nominal = weights / weights.sum() * n_pre * bar          # durée idéale de chaque étape (s)
    max_bars = max(3, int(np.ceil(nominal.max() * 1.7 / bar)))
    allocs = []
    for N in (n_pre - 1, n_pre, n_pre + 1):
        if N < 5:
            continue
        for combo in itertools.product(range(1, max_bars + 1), repeat=5):
            if sum(combo) == N:
                L = np.array(combo) * bar
                shape = float(np.exp(-0.8 * np.sum(((L - nominal) / nominal) ** 2)))
                allocs.append((np.array(combo), shape))
    n_post = max(1, int(np.ceil(cfg["post_drop_min"] / bar)))
    while n_pre * bar + n_post * bar < cfg["target_duration"] - bar * 0.5:
        n_post += 1

    # présence (fraction du temps où la piste est audible) en O(1) grâce aux sommes cumulées
    thr = {k: 0.3 * p90[k] for k in ("vocals", "other", "bass", "drums")}
    # max glissant : une batterie « clairsemée » (coups espacés) compte comme présente
    from scipy.ndimage import maximum_filter1d

    hold = {"vocals": 0.4, "other": 0.4, "bass": 0.6, "drums": 0.9}
    csum = {k: np.concatenate([[0], np.cumsum(
        maximum_filter1d(env[k], size=max(1, int(hold[k] * ENV_RATE))) > thr[k])]) for k in thr}

    def pres(k, a, b):
        i = int(np.clip(a * ENV_RATE, 0, len(csum[k]) - 1))
        j_ = int(np.clip(b * ENV_RATE, 0, len(csum[k]) - 1))
        return (csum[k][j_] - csum[k][i]) / max(j_ - i, 1)

    # piste qu'on doit entendre arriver à chaque étape
    stage_stem = ("vocals", "vocals", "other", "bass", "drums")

    win = int(10 * ENV_RATE)
    peak = max(np.convolve(env["mix"], np.ones(win) / win, mode="valid").max(), 1e-9)
    lowenv = env["bass"] / p90["bass"] + env["drums"] / p90["drums"]

    # ─── 1. « drops » explicites : retour brutal basse + batterie après une coupure ───
    def jump(b):
        post_, pre_ = _mean(lowenv, b + 0.02, b + 2.5), _mean(lowenv, b - 3.2, b - 0.15)
        return float(np.clip((post_ - pre_) / (post_ + 1e-9), 0, 1))

    jumps = np.array([jump(b) for b in beats])
    events = [k for k in range(len(beats))
              if jumps[k] >= 0.45 and jumps[k] == jumps[max(0, k - 2):k + 3].max()]

    # candidats : (indice du temps du drop, force de l'attaque)
    if cfg.get("drop_time") is not None:
        k = int(np.argmin(np.abs(beats - float(cfg["drop_time"]))))
        cand_beats = [(k, max(jumps[k], 0.3))]
    elif events:
        # affinage : l'attaque exacte (fenêtres courtes) parmi les temps voisins
        def short_jump(b):
            return _mean(lowenv, b, b + 0.6) - _mean(lowenv, b - 0.7, b - 0.05)

        refined = {}
        for k in events:
            near = [q for q in range(k - 2, k + 3) if 0 <= q < len(beats)]
            q = max(near, key=lambda q: short_jump(beats[q]))
            refined[q] = max(refined.get(q, 0), jumps[k])
        cand_beats = sorted(refined.items())
    else:  # morceau sans coupure : tous les 1ers temps, l'attaque compte moins
        cand_beats = [(int(np.argmin(np.abs(beats - d))), 0.3) for d in downbeats]

    def evaluate(cand_beats):
        best, best_score, ranked = None, -1.0, []
        for k, strength in cand_beats:
            db = list(beats[k % 4::4])            # mesures calées sur le temps du drop
            j = db.index(beats[k])
            if j + n_post >= len(db):
                continue
            d = db[j]
            post = _mean(env["mix"], d, d + 10)
            loud = post / peak                      # 1 = la partie la plus intense du morceau
            voc_post = pres("vocals", d, d + 10)
            drop_score = strength * loud ** 2 * (0.6 + 0.4 * voc_post) * (1 - 0.15 * d / duration)
            # meilleure répartition des étapes : chaque étape doit apporter un son audible
            local_best = None
            for combo, shape in allocs:
                n = int(combo.sum())
                if j - n < 0:
                    continue
                cum = np.concatenate([[0], np.cumsum(combo)])
                st = [db[j - n + c] for c in cum]
                v = [pres(stage_stem[i], st[i], st[i + 1]) for i in range(5)]
                # 0/5 et 1/5 : on n'entend QUE la voix → elle doit être là quasiment tout le temps
                sc = (0.05 + min(v[0], v[1])) ** 1.5 * float(np.prod([0.3 + 0.7 * x for x in v[2:]])) * shape
                if local_best is None or sc > local_best[0]:
                    local_best = (sc, st, v)
            if local_best is None:
                continue
            score = drop_score * local_best[0] ** 0.5
            ranked.append((score, d, local_best[1][0], local_best[2], strength))
            if score > best_score:
                best, best_score = (j, local_best[1], db), score
        return best, best_score, ranked

    best, best_score, ranked = evaluate(cand_beats)
    if best is None and cfg.get("drop_time") is None:
        # extrait court / pas de drop exploitable : on essaie tous les 1ers temps
        best, best_score, ranked = evaluate([(int(np.argmin(np.abs(beats - d))), 0.3) for d in downbeats])

    if _grid is None and ranked:
        for sc, d, s0, v, stg in sorted(ranked, reverse=True)[:4]:
            print(f"    candidat drop {d:6.2f}s (attaque {stg:.2f}, début {s0:6.2f}s) score {sc:.3f} · "
                  + " ".join(f"{n}:{x:.0%}" for n, x in zip(("voix", "voix", "mélo", "basse", "batt"), v)))
    if best is None:
        raise RuntimeError("morceau trop court pour la durée demandée")
    j, st, db = best
    start, drop = st[0], st[-1]
    end = db[j + n_post]
    rel = lambda t: float(t - start)  # noqa: E731
    return Timeline(
        tempo=tempo, bar=bar, start=float(start), drop=float(drop), end=float(end),
        transitions=[rel(t) for t in st[1:]],
        beats=[rel(b) for b in beats if start - 0.01 <= b <= end + 2],
        downbeats=[rel(b) for b in db if start - 0.01 <= b <= end + 2],
        score=float(best_score),
    )


def quick_window(mix: np.ndarray, sr: int, pre: float, post: float, margin: float = 8.0) -> tuple[float, float]:
    """Estimation rapide (sans séparation) de la fenêtre utile du morceau, pour ne passer dans
    Demucs que l'extrait nécessaire : repère le meilleur « drop » sur le son complet
    (retour brutal des graves après une coupure + intensité qui suit), puis renvoie
    [drop - pre - marge, drop + post + marge]."""
    from scipy.signal import butter, sosfiltfilt

    mono = mix.mean(0) if mix.ndim == 2 else mix
    duration = len(mono) / sr
    need = pre + post + 2 * margin
    if duration <= need + 4:
        return 0.0, duration
    low = sosfiltfilt(butter(4, 150, btype="low", fs=sr, output="sos"), mono)
    mid = sosfiltfilt(butter(2, [300, 3500], btype="band", fs=sr, output="sos"), mono)
    lowenv, midenv, env = _env(low, sr), _env(mid, sr), _env(mono, sr)
    tempo, beats, downbeats = beat_grid(mono, sr, low)
    win = int(10 * ENV_RATE)
    peak = max(np.convolve(env, np.ones(win) / win, mode="valid").max(), 1e-9)
    mid_thr = 0.3 * np.percentile(midenv, 90)
    best, best_s = None, -1.0
    for d in downbeats:
        if d - pre - margin < 0 or d + post + margin > duration:
            continue
        post_l = _mean(lowenv, d + 0.02, d + 2.5)
        pre_l = _mean(lowenv, d - 3.2, d - 0.15)
        jump = float(np.clip((post_l - pre_l) / (post_l + 1e-9), 0, 1))
        loud = _mean(env, d, d + 10) / peak
        # la montée doit contenir du médium (voix / mélodie) : pas d'intro vide
        presence = _presence(midenv, d - pre, d, mid_thr)
        s = (0.35 + jump) * loud ** 2 * (0.2 + presence) * (1 - 0.15 * d / duration)
        if s > best_s:
            best, best_s = d, s
    if best is None:
        c = duration * 0.4
        return max(0.0, c - need / 2), min(duration, c + need / 2)
    return max(0.0, best - pre - margin), min(duration, best + post + margin)
