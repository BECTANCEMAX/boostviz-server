"""Simulation déterministe de la balle qui rebondit dans les anneaux.

Principe :
  * La géométrie du trajet (points de rebond) ne dépend que de la graine.
  * La vitesse instantanée suit l'énergie de la musique entendue : v(t) = v0·k·(0.7 + 0.65·e(t)).
  * Pour chaque anneau, on choisit le rebond n et le facteur k tels que la balle touche
    l'anneau exactement à l'instant de la transition (calée sur un 1er temps de mesure).
  * La brèche de l'anneau tourne à vitesse constante ; sa phase est choisie pour qu'elle
    soit sous la balle à cet instant précis, et sa vitesse pour qu'aucun rebond précédent
    ne tombe dedans.
"""
from __future__ import annotations

import math

import numpy as np

SUB = 4  # échantillons de position par image (traînée lisse, coins de rebond nets)


def _rng(seed: int):
    return np.random.default_rng(seed)


def _hit(p: np.ndarray, u: np.ndarray, R: float) -> tuple[float, np.ndarray]:
    b = float(p @ u)
    c = float(p @ p) - R * R
    s = -b + math.sqrt(max(b * b - c, 0.0))
    return s, p + s * u


def _angdist(a: float, b: float) -> float:
    d = (a - b + math.pi) % (2 * math.pi) - math.pi
    return abs(d)


def bounce_path(p0, u0, R: float, max_len: float, rng, max_dev=0.32):
    """Liste de (longueur cumulée, point, angle) des impacts sur le cercle de rayon R (centré en 0)."""
    p, u = np.array(p0, float), np.array(u0, float)
    u /= np.linalg.norm(u)
    pts, L = [], 0.0
    while L < max_len and len(pts) < 400:
        s, q = _hit(p, u, R)
        L += s
        n = q / np.linalg.norm(q)
        pts.append((L, q.copy(), math.atan2(q[1], q[0]), u.copy()))
        r = u - 2 * (u @ n) * n
        # légère déviation pour éviter les figures géométriques répétitives
        for _ in range(8):
            d = rng.uniform(-max_dev, max_dev)
            c, s_ = math.cos(d), math.sin(d)
            cand = np.array([c * r[0] - s_ * r[1], s_ * r[0] + c * r[1]])
            if cand @ n < -0.35:
                r = cand
                break
        else:
            r = -n * 0.6 + r * 0.4
            r /= np.linalg.norm(r)
        p, u = q, r
    return pts


def simulate(radii: list[float], ball_r: float, ring_w: float, gap_half: float,
             transitions: list[float], level: np.ndarray, fps: int, n_frames: int,
             v0: float, seed: int) -> dict:
    rng = _rng(seed)
    dt = 1.0 / fps
    speed = 0.7 + 0.65 * np.clip(level, 0, 1.4)          # profil (sans k) par image
    S = np.concatenate([[0.0], np.cumsum(speed * v0 * dt)])  # distance cumulée « nominale »

    def S_at(t):
        x = t * fps
        i = int(np.clip(math.floor(x), 0, len(S) - 2))
        return S[i] + (S[i + 1] - S[i]) * (x - i)

    def t_at(dist, lo_t):
        # inverse de S (S monotone)
        target = dist
        i = int(np.searchsorted(S, target))
        i = int(np.clip(i, 1, len(S) - 1))
        f = (target - S[i - 1]) / max(S[i] - S[i - 1], 1e-9)
        return max(lo_t, (i - 1 + f) / fps)

    rings = []
    p = np.array([18.0, -36.0])
    ang0 = rng.uniform(0, 2 * math.pi)
    u = np.array([math.cos(ang0), math.sin(ang0)])
    t_start = 0.0
    segments = []  # (t0, t1, p0, p1)

    for i, R in enumerate(radii):
        Rc = R - ring_w / 2 - ball_r
        T = transitions[i]
        nominal = S_at(T) - S_at(t_start)
        sub_rng = _rng(seed * 1000 + i)
        path = bounce_path(p, u, Rc, nominal * 1.6, sub_rng)
        best = None
        for n, (Ln, q, th, uin) in enumerate(path):
            k = Ln / nominal
            if not (0.72 <= k <= 1.5) or n < 1:
                continue
            # instants des rebonds précédents avec ce k
            times = [t_at(S_at(t_start) + path[j][0] / k, t_start) for j in range(n)]
            angs = [path[j][2] for j in range(n)]
            for w_abs in (0.55, 0.75, 0.95, 1.15, 1.35, 0.4):
                for sign in ((1, -1) if i % 2 == 0 else (-1, 1)):
                    w = w_abs * sign
                    phi = th - w * T
                    margin = min((_angdist(a, phi + w * tj) for a, tj in zip(angs, times)),
                                 default=math.pi) - gap_half
                    score = min(margin, 0.6) - 0.35 * abs(math.log(k)) - 0.02 * w_abs
                    if margin > 0.12 and (best is None or score > best[0]):
                        best = (score, n, k, w, phi)
        if best is None:
            # repli : rebond le plus proche de k=1, brèche lente
            n = int(np.argmin([abs(math.log(max(L_ / nominal, 1e-3))) for L_, *_ in path]))
            k = path[n][0] / nominal
            w = 0.5
            best = (0, n, k, w, path[n][2] - w * T)
            print(f"  ! anneau {i}: aucune configuration parfaite, repli")
        _, n, k, w, phi = best
        rings.append({"radius": R, "omega": w, "phase": phi, "k": k, "escape": T,
                      "bounces": [t_at(S_at(t_start) + path[j][0] / k, t_start) for j in range(n)],
                      "angles": [round(path[j][2], 4) for j in range(n)]})
        # segments du trajet pour cette étape
        prev_p, prev_t = p.copy(), t_start
        for j in range(n + 1):
            tj = T if j == n else t_at(S_at(t_start) + path[j][0] / k, t_start)
            segments.append((prev_t, tj, prev_p, path[j][1].copy(), k))
            prev_p, prev_t = path[j][1].copy(), tj
        # la balle sort par la brèche dans sa direction d'arrivée
        p = path[n][1].copy()
        u = path[n][3].copy()
        t_start = T

    # vol final après le dernier anneau (sort de l'écran)
    k_last = rings[-1]["k"]
    t_end = n_frames / fps + 1
    far = p + u * (S_at(t_end) - S_at(t_start)) * k_last
    segments.append((t_start, t_end, p, far, k_last))

    # échantillonnage : SUB positions par image, interpolées en distance (vitesse variable)
    samples = []
    seg_i = 0
    for fi in range(n_frames * SUB):
        t = fi / (fps * SUB)
        while seg_i < len(segments) - 1 and t > segments[seg_i][1]:
            seg_i += 1
        t0, t1, a, b, _ = segments[seg_i]
        d0, d1 = S_at(t0), S_at(t1)
        f = 0.0 if d1 - d0 < 1e-9 else np.clip((S_at(t) - d0) / (d1 - d0), 0, 1)
        pos = a + (b - a) * f
        samples.extend([round(float(pos[0]), 1), round(float(pos[1]), 1)])

    return {"rings": rings, "ball": samples, "sub": SUB}


def particles(rings: list[dict], gap_half: float, onsets: dict, transitions: list[float],
              fps: int, n_frames: int, radii: list[float], seed: int) -> list[list[float]]:
    """Événements de particules [t0, x, y, vx, vy, life, size, kind].
    kind 0 = éclatement d'anneau, 1 = étincelle sur attaque, 2 = étincelle du visualiseur."""
    rng = _rng(seed + 99)
    ev = []
    # éclatement de chaque anneau à l'instant où la balle s'échappe
    for i, r in enumerate(rings):
        T, R, w = r["escape"], r["radius"], r["omega"]
        gap_c = r["phase"] + w * T
        count = int(110 + 25 * i)
        for _ in range(count):
            a = gap_c + gap_half + rng.uniform(0, 2 * math.pi - 2 * gap_half)
            rr = R + rng.normal(0, 3)
            x, y = rr * math.cos(a), rr * math.sin(a)
            radial = rng.normal(0, 1) * 70 + 25
            tang = w * R * rng.uniform(0.5, 1.1)
            vx = math.cos(a) * radial - math.sin(a) * tang
            vy = math.sin(a) * radial + math.cos(a) * tang
            ev.append([T, x, y, vx, vy, rng.uniform(0.9, 2.2), rng.uniform(2.0, 5.0), 0])

    # petites étincelles à chaque impact de la balle sur un anneau
    for r in rings:
        R = r["radius"]
        for tb, ab in zip(r["bounces"], r.get("angles", [])):
            for _ in range(7):
                a = ab + rng.normal(0, 0.06)
                inward = rng.uniform(40, 160)
                tang = rng.normal(0, 120)
                vx = -math.cos(a) * inward - math.sin(a) * tang
                vy = -math.sin(a) * inward + math.cos(a) * tang
                ev.append([tb, (R - 4) * math.cos(a), (R - 4) * math.sin(a), vx, vy,
                           rng.uniform(0.3, 0.6), rng.uniform(2.0, 3.6), 1])

    # étincelles sur les attaques des pistes audibles
    unlock = {"vocals": 0, "other": 1, "bass": 2, "drums": 3}
    drop = transitions[-1]
    for stem, ons in onsets.items():
        start = transitions[unlock[stem]]
        for f, strength in ons:
            t = f / fps
            if t < start + 0.05:
                continue
            if t < drop:
                stage = next(i for i, tt in enumerate(transitions) if t < tt)
                R = radii[stage]
                n = int(round(1 + strength * (3 if stem == "drums" else 2)))
                for _ in range(n):
                    a = rng.uniform(0, 2 * math.pi)
                    rr = R + rng.normal(0, 5)
                    sp = rng.uniform(15, 60) * (1 if rng.random() < 0.5 else -1)
                    ev.append([t, rr * math.cos(a), rr * math.sin(a), math.cos(a) * sp,
                               math.sin(a) * sp, rng.uniform(0.5, 1.1), rng.uniform(1.6, 3.2), 1])
            elif stem in ("drums", "bass"):
                n = int(round(2 + strength * 4))
                for _ in range(n):
                    a = rng.uniform(0, 2 * math.pi)
                    rr = rng.uniform(300, 470)
                    sp = rng.uniform(60, 180)
                    ev.append([t, rr * math.cos(a), rr * math.sin(a), math.cos(a) * sp,
                               math.sin(a) * sp, rng.uniform(0.6, 1.3), rng.uniform(1.6, 3.0), 2])
    ev.sort(key=lambda e: e[0])
    return [[round(v, 2) for v in e[:7]] + [e[7]] for e in ev]
