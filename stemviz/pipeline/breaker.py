"""Template 2 « Ring Breaker » : la balle rebondit dans le disque central puis, sur la musique,
s'échappe en spirale et détruit des centaines d'anneaux fins ; un compteur descend jusqu'à 0.

Tout est précalculé ici (déterministe) :
  * calendrier des « cassages » calé sur les mesures et l'énergie basse + batterie ;
  * trajectoire de la balle (rebonds calés pour toucher le bord pile au début de chaque cassage,
    spirale dont l'avancée suit les coups de batterie) ;
  * traits « gommés » dans les anneaux (en coordonnées d'anneaux, ils suivent l'effondrement) ;
  * décalage d'anneaux (effondrement) et compteur, image par image.
"""
from __future__ import annotations

import math

import numpy as np

from .physics import bounce_path

SUB = 4
COLLAPSE = 0.42      # s — les anneaux restants se resserrent vers le centre
STROKE_RATE = 90     # points de trait par seconde


def _ease_inout(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def schedule(tl, stem_levels: dict, fps: int, n_frames: int, fade_out: float) -> list[dict]:
    """Liste des cassages [{t0, t1, energy, big}] calés sur les temps."""
    beat = tl.bar / 4
    drums = np.asarray(stem_levels["drums"], float) / 100
    bass = np.asarray(stem_levels["bass"], float) / 100
    other = np.asarray(stem_levels["other"], float) / 100
    energy = np.clip(0.45 * drums + 0.35 * bass + 0.2 * other, 0, 1.4)

    def e_between(a, b):
        i, j = int(a * fps), max(int(b * fps), int(a * fps) + 1)
        return float(energy[i:j].mean()) if i < len(energy) else 0.0

    drop = tl.drop - tl.start
    down = [d for d in tl.downbeats if d >= -1e-3]
    # le final : le dernier cassage détruit tout, il doit finir ~2,6 s avant la fin du fondu
    final_end = fade_out - 2.6
    breaks = []
    t_free = 0.9  # première seconde : la balle rebondit, compteur plein
    for i, d0 in enumerate(down):
        if d0 < t_free - 1e-6:
            continue
        if d0 + 2 * beat > final_end - 4 * beat - tl.bar:
            break
        e = e_between(d0, d0 + tl.bar)
        is_drop = abs(d0 - drop) < beat * 0.6
        if is_drop:
            L, calm = 8, 4
        elif e >= 0.55:
            L, calm = 6, 2
        elif e >= 0.28:
            L, calm = 4, 4
        else:
            continue  # partie calme : la balle rebondit
        t0, t1 = d0, min(d0 + L * beat, final_end - 4 * beat - 0.3)
        if t1 - t0 < 1.5 * beat:
            continue
        breaks.append({"t0": t0, "t1": t1, "energy": max(e, 0.2), "big": is_drop})
        t_free = t1 + calm * beat - 0.02
    # cassage final : sur la dernière mesure disponible, détruit tous les anneaux visibles
    last_down = [d for d in down if d <= final_end - 4 * beat and (not breaks or d >= breaks[-1]["t1"] + 0.3)]
    if last_down:
        t0 = last_down[-1]
        breaks.append({"t0": t0, "t1": min(t0 + 4 * beat, final_end), "energy": 1.0, "big": True, "final": True})
    return breaks


def simulate(breaks: list[dict], layout: dict, level: np.ndarray, drums: np.ndarray, fps: int,
             n_frames: int, counter_start: int, seed: int) -> dict:
    rng = np.random.default_rng(seed + 202)
    r0, gap, ball_r = layout["innerRadius"], layout["gap"], layout["ballRadius"]
    max_r = layout["maxRadius"]
    Rc = r0 - ball_r - 4                       # rayon de rebond dans le disque central
    dt = 1.0 / fps
    v0 = layout["ballSpeed"]
    speed = 0.7 + 0.65 * np.clip(level, 0, 1.4)
    S = np.concatenate([[0.0], np.cumsum(speed * v0 * dt)])

    def S_at(t):
        x = t * fps
        i = int(np.clip(math.floor(x), 0, len(S) - 2))
        return S[i] + (S[i + 1] - S[i]) * (x - i)

    def t_at(dist):
        i = int(np.clip(np.searchsorted(S, dist), 1, len(S) - 1))
        f = (dist - S[i - 1]) / max(S[i] - S[i - 1], 1e-9)
        return (i - 1 + f) / fps

    # nombre d'anneaux détruits par cassage (énergie × durée), le final vide l'écran
    for b in breaks:
        if b.get("final"):
            b["n"] = int(math.ceil((max_r - Rc) / gap)) + 4
        else:
            n = (b["t1"] - b["t0"]) * 22 * (0.55 + 0.75 * b["energy"]) * (0.85 + 0.3 * rng.random())
            if b["big"]:
                n *= 1.3
            b["n"] = int(np.clip(round(n), 14, int((max_r * 0.82 - Rc) / gap)))
    total = sum(b["n"] for b in breaks)

    segs = []        # (t0, t1, kind, data) — positions de la balle
    strokes = []     # traits gommés
    dv_keys = []     # (t, D) points de contrôle du décalage d'anneaux
    D = 0
    # départ : centre du disque, direction aléatoire
    p = np.array([10.0, -20.0])
    a0 = rng.uniform(0, 2 * math.pi)
    u = np.array([math.cos(a0), math.sin(a0)])
    t_cur = 0.0

    def calm_to(t_end, p, u, t_start):
        """Rebonds dans le disque, dernier impact pile à t_end. Retourne (angle impact, dir d'arrivée)."""
        nominal = max(S_at(t_end) - S_at(t_start), 1e-6)
        path = bounce_path(p, u, Rc, nominal * 2.2 + 4 * Rc, np.random.default_rng(int(t_end * 1000) + seed))
        best = min(range(len(path)), key=lambda n: abs(math.log(max(path[n][0] / nominal, 1e-3))))
        k = path[best][0] / nominal
        prev_p, prev_t = p.copy(), t_start
        for j in range(best + 1):
            tj = t_end if j == best else t_at(S_at(t_start) + path[j][0] / k)
            tj = min(max(tj, prev_t), t_end)
            segs.append((prev_t, tj, "line", (prev_p.copy(), path[j][1].copy())))
            prev_p, prev_t = path[j][1].copy(), tj
        return path[best][2], path[best][3]

    for bi, b in enumerate(breaks):
        # 1) phase calme jusqu'au début du cassage
        th0, uin = calm_to(b["t0"], p, u, t_cur)
        spin = 1.0 if (math.cos(th0) * uin[1] - math.sin(th0) * uin[0]) >= 0 else -1.0
        # 2) spirale vers l'extérieur ; l'avancée radiale suit la batterie
        t0, t1 = b["t0"], b["t1"]
        i0, i1 = int(t0 * fps), max(int(t1 * fps), int(t0 * fps) + 2)
        w = 0.35 + np.clip(drums[i0:i1], 0, 1.5) + 0.3 * np.clip(level[i0:i1], 0, 1.4)
        F = np.concatenate([[0], np.cumsum(w)])
        F = F / F[-1]
        rho_end = Rc + b["n"] * gap
        turns = (rho_end - Rc) / (2 * math.pi * 210) + 0.35 + 0.25 * rng.random()
        if b.get("final"):
            turns *= 0.6
        n_pts = max(8, int((t1 - t0) * STROKE_RATE))
        pts = []
        base_w = 62 if not b["big"] else 80
        for k in range(n_pts + 1):
            tt = t0 + (t1 - t0) * k / n_pts
            f = np.interp((tt - t0) * fps, np.arange(len(F)), F)
            ease_in = min(1.0, (tt - t0) / 0.18)  # décollage progressif
            rho = Rc + (rho_end - Rc) * f
            th = th0 + spin * 2 * math.pi * turns * (0.55 * f + 0.45 * (tt - t0) / (t1 - t0))
            A = rho + D * gap
            dr = float(drums[min(int(tt * fps), len(drums) - 1)])
            width = base_w * (0.6 + 0.3 * rng.random() + 0.35 * min(dr, 1.2)) * (0.35 + 0.65 * ease_in)
            pts.append([round(tt, 4), round(th, 4), round(A, 2), round(width, 1)])
        strokes.append({"t0": t0, "t1": t1, "D0": D, "pts": pts, "seed": int(rng.integers(1 << 30))})
        segs.append((t0, t1, "spiral", (th0, spin, turns, Rc, rho_end, F, t0, t1)))
        b["D0"] = D
        dv_keys.append((t1, D))
        D_new = D + b["n"]
        if b.get("final"):
            dv_keys.append((t1 + 0.01, D))
            break
        # 3) effondrement : les anneaux restants se resserrent, la balle est ramenée au bord du disque
        th_end = th0 + spin * 2 * math.pi * turns
        dv_keys.append((t1 + COLLAPSE, D_new))
        segs.append((t1, t1 + COLLAPSE, "collapse", (th_end, spin, rho_end, D, D_new, gap, t1)))
        D = D_new
        th_c = th_end + spin * 0.35
        p = np.array([math.cos(th_c), math.sin(th_c)]) * Rc
        inward = -p / np.linalg.norm(p)
        rot = spin * (0.35 + 0.5 * rng.random())
        u = np.array([inward[0] * math.cos(rot) - inward[1] * math.sin(rot),
                      inward[0] * math.sin(rot) + inward[1] * math.cos(rot)])
        t_cur = t1 + COLLAPSE

    # après le dernier cassage non final : rebonds jusqu'à la fin
    if not breaks or not breaks[-1].get("final"):
        calm_to(n_frames / fps + 1, p, u, t_cur)

    # ── échantillonnage de la balle
    def pos_at(t):
        for (a, b_, kind, dat) in segs:
            if t <= b_ + 1e-9:
                break
        else:
            a, b_, kind, dat = segs[-1]
        if kind == "line":
            p0, p1 = dat
            d0, d1 = S_at(a), S_at(b_)
            f = 0.0 if d1 - d0 < 1e-9 else float(np.clip((S_at(t) - d0) / (d1 - d0), 0, 1))
            return p0 + (p1 - p0) * f
        if kind == "spiral":
            th0, spin, turns, Rc_, rho_end, F, t0, t1 = dat
            tt = min(max(t, t0), t1)
            f = np.interp((tt - t0) * fps, np.arange(len(F)), F)
            rho = Rc_ + (rho_end - Rc_) * f
            th = th0 + spin * 2 * math.pi * turns * (0.55 * f + 0.45 * (tt - t0) / (t1 - t0))
            if t > t1:  # final : la balle continue tout droit hors de l'écran
                rho += (t - t1) * 900
            return np.array([math.cos(th), math.sin(th)]) * rho
        th_end, spin, rho_end, D0, D1, gap_, t1 = dat
        e = float(_ease_inout((t - t1) / COLLAPSE))
        rho = rho_end - (D1 - D0) * gap_ * e
        th = th_end + spin * 0.35 * e
        return np.array([math.cos(th), math.sin(th)]) * rho

    # le dernier segment (spirale finale) se prolonge
    ball = []
    for fi in range(n_frames * SUB):
        q = pos_at(fi / (fps * SUB))
        ball.extend([round(float(q[0]), 1), round(float(q[1]), 1)])

    # ── décalage d'anneaux (lissé) et compteur, par image
    dv = np.zeros(n_frames)
    destroyed = np.zeros(n_frames)
    for fi in range(n_frames):
        t = fi / fps
        Dv, Dc = 0.0, 0.0
        for b in breaks:
            if t < b["t0"]:
                break
            if t <= b["t1"]:
                # compteur : anneaux franchis par la balle
                rho = float(np.hypot(*pos_at(t)))
                Dc = b["D0"] + np.clip(math.floor((rho - Rc) / gap), 0, b["n"])
                Dv = b["D0"]
                break
            Dc = b["D0"] + b["n"]
            if b.get("final"):
                Dv = b["D0"]
            elif t < b["t1"] + COLLAPSE:
                Dv = b["D0"] + b["n"] * float(_ease_inout((t - b["t1"]) / COLLAPSE))
            else:
                Dv = b["D0"] + b["n"]
        dv[fi], destroyed[fi] = Dv, Dc
    scale = counter_start / max(total, 1)
    counter = np.maximum(0, np.round(counter_start - destroyed * scale)).astype(int)

    return {
        "ball": ball, "sub": SUB, "strokes": strokes,
        "dv": np.round(dv, 3).tolist(), "counter": counter.tolist(),
        "breaks": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in b.items()} for b in breaks],
        "totalRings": total,
    }
