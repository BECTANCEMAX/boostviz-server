"""Template 2 « tunnel d'anneaux » (fidèle à la référence) :

* La balle vit dans le rond central → son étouffé, le décor est à l'arrêt.
* Sur un temps fort elle sort au bord du rond → son au max, et elle AVANCE : la caméra la suit,
  donc ce sont les anneaux qui défilent vers le centre et disparaissent dans le rond.
  Chaque anneau a un espace (une ouverture) qui arrive pile sous la balle au moment où l'anneau
  la traverse ; ces ouvertures, qui continuent de tourner avec leurs anneaux, dessinent la traînée
  noire en spirale derrière la balle. Le compteur = anneaux restants.
* Elle rentre dans le rond pile sur un temps → son étouffé, le décor s'arrête.
"""
from __future__ import annotations

import math

import numpy as np

SUB = 4
TAU = 2 * math.pi
SWING = 1.5         # s — l'anneau pivote vers sa position d'ouverture juste avant la balle
EXIT_T = 0.12        # s — sortie / rentrée de la balle entre l'intérieur du rond et sa position « tunnel »


def _wrap(a):
    return (a + math.pi) % TAU - math.pi


def schedule(tl, stem_levels: dict, fps: int, fade_out: float) -> list[dict]:
    """Phases « dehors » [{t_out, t_in, final, drop}] calées sur les 1ers temps de mesure."""
    drums = np.asarray(stem_levels["drums"], float) / 100
    bass = np.asarray(stem_levels["bass"], float) / 100
    other = np.asarray(stem_levels["other"], float) / 100
    energy = np.clip(0.45 * drums + 0.35 * bass + 0.2 * other, 0, 1.4)

    def e_between(a, b):
        i, j = int(a * fps), max(int(b * fps), int(a * fps) + 1)
        return float(energy[i:j].mean()) if i < len(energy) else 0.0

    down = [d for d in tl.downbeats if d >= -1e-3]
    drop = tl.drop - tl.start
    jd = int(np.argmin([abs(d - drop) for d in down]))
    final_bar = max(i for i, d in enumerate(down) if d <= fade_out - 4.5)
    exits = []

    def add(i_out, i_in, final=False):
        exits.append({"t_out": down[i_out], "t_in": None if final else down[i_in],
                      "final": final, "drop": i_out == jd})

    if jd >= 4:
        add(jd - 3, jd - 1)
    i = jd
    while i < final_bar:
        e = e_between(down[i], down[min(i + 1, len(down) - 1)])
        if i == jd:
            out, calm = 4, 1
        elif e >= 0.55:
            out, calm = 3, 1
        elif e >= 0.28:
            out, calm = 2, 1
        else:
            out, calm = 1, 2
        if i + out > final_bar - 1:
            out = final_bar - 1 - i
            if out < 1:
                break
        add(i, i + out)
        i += out + calm
    add(final_bar, None, final=True)
    return exits


def _circle_hit_inside(p, u, R):
    b = float(p @ u)
    c = float(p @ p) - R * R
    return -b + math.sqrt(max(b * b - c, 0.0))


def simulate(exits: list[dict], layout: dict, level: np.ndarray, energy: np.ndarray, fps: int,
             n_frames: int, fade_out: float, seed: int) -> dict:
    rng = np.random.default_rng(seed + 404)
    r0, sp, ball_r, ring_w = layout["innerRadius"], layout["spacing"], layout["ballRadius"], layout["ringWidth"]
    max_r = layout["maxRadius"]
    d_off = layout["ballOffset"]                       # la balle « avance » à r0 + d_off
    r_ball = r0 + d_off
    Rc = r0 - ring_w / 2 - ball_r - 1
    v0 = layout["ballSpeed"]
    dt = 1.0 / fps
    T = n_frames / fps
    speed = 0.75 + 0.6 * np.clip(level, 0, 1.4)
    S = np.concatenate([[0.0], np.cumsum(speed * v0 * dt)])

    def S_at(t):
        x = t * fps
        i = int(np.clip(math.floor(x), 0, len(S) - 2))
        return S[i] + (S[i + 1] - S[i]) * (x - i)

    def t_at(dist):
        i = int(np.clip(np.searchsorted(S, dist), 1, len(S) - 1))
        f = (dist - S[i - 1]) / max(S[i] - S[i - 1], 1e-9)
        return (i - 1 + f) / fps

    # ── progression P(t) dans le tunnel (px) : n'avance que dehors, vitesse = énergie de la musique
    adv = np.zeros(n_frames)
    for x in exits:
        a = x["t_out"] + EXIT_T
        b = (x["t_in"] - EXIT_T) if x["t_in"] is not None else T
        i0, i1 = int(a * fps), min(int(b * fps), n_frames)
        if i1 > i0:
            ramp = np.minimum(1, np.minimum(np.arange(i1 - i0) + 1, i1 - i0 - np.arange(i1 - i0)) / (0.12 * fps))
            adv[i0:i1] = layout["advanceSpeed"] * (0.55 + 0.75 * np.clip(energy[i0:i1], 0, 1.3)) * ramp
    P = np.concatenate([[0.0], np.cumsum(adv * dt)])[:n_frames]

    def P_at(t):
        x = t * fps
        i = int(np.clip(math.floor(x), 0, n_frames - 2))
        return P[i] + (P[i + 1] - P[i]) * (x - i)

    # fin du tunnel : le dernier anneau passe sous la balle ~1,8 s avant la fin du fondu
    t_last = fade_out - 1.8
    n_rings = int((P_at(t_last) + d_off) // sp)
    rho = np.arange(1, n_rings + 1) * sp            # rayon « monde » de chaque anneau

    # ── trajectoire de la balle
    segs = []           # (t0, t1, kind, data)
    doors = []

    def calm(p, u, t0, t_end):
        nominal = max(S_at(t_end) - S_at(t0), 1e-6)
        pts, L = [], 0.0
        q, w = p.copy(), u.copy()
        while L < nominal * 2.4 + 4 * Rc and len(pts) < 300:
            s = _circle_hit_inside(q, w, Rc)
            L += s
            q = q + s * w
            n = q / np.linalg.norm(q)
            pts.append((L, q.copy(), w.copy()))
            r = w - 2 * (w @ n) * n
            for _ in range(10):
                d = rng.uniform(-0.3, 0.3)
                c, s_ = math.cos(d), math.sin(d)
                cand = np.array([c * r[0] - s_ * r[1], s_ * r[0] + c * r[1]])
                if cand @ n < -0.35:
                    r = cand
                    break
            w = r
        nb = min(range(len(pts)), key=lambda n: abs(math.log(max(pts[n][0] / nominal, 1e-3))))
        k = pts[nb][0] / nominal
        prev_p, prev_t = p.copy(), t0
        for j in range(nb + 1):
            tj = t_end if j == nb else min(max(t_at(S_at(t0) + pts[j][0] / k), prev_t), t_end)
            segs.append((prev_t, tj, "line", (prev_p.copy(), pts[j][1].copy())))
            prev_p, prev_t = pts[j][1].copy(), tj
        return pts[nb][1].copy(), pts[nb][2].copy()

    # angle de la balle pendant qu'elle avance : dérive lente + ondulation (comme la référence)
    drift_dir = 1.0 if rng.random() < 0.5 else -1.0

    def theta_adv(x, t):
        tt = t - x["t_out"]
        return x["theta0"] + drift_dir * (0.3 * tt + 0.22 * math.sin(tt * 1.6 + x["ph"]))

    p = np.array([10.0, -20.0])
    a = rng.uniform(0, TAU)
    u = np.array([math.cos(a), math.sin(a)])
    t_cur = 0.0
    for x in exits:
        q, w = calm(p, u, t_cur, x["t_out"])
        x["theta0"] = math.atan2(q[1], q[0])
        x["ph"] = rng.uniform(0, TAU)
        doors.append((x["t_out"], x["theta0"]))
        segs.append((x["t_out"], x["t_out"] + EXIT_T, "radial", (x, Rc, r_ball, x["t_out"], True)))
        t_end_adv = (x["t_in"] - EXIT_T) if x["t_in"] is not None else T + 1
        segs.append((x["t_out"] + EXIT_T, t_end_adv, "adv", (x,)))
        if x["t_in"] is None:
            break
        th_in = theta_adv(x, t_end_adv)
        segs.append((t_end_adv, x["t_in"], "radial", (x, r_ball, Rc, t_end_adv, False)))
        doors.append((t_end_adv, th_in))
        p = np.array([math.cos(th_in), math.sin(th_in)]) * (Rc - 0.5)
        inward = -p / np.linalg.norm(p)
        rot = rng.uniform(-0.6, 0.6)
        u = np.array([inward[0] * math.cos(rot) - inward[1] * math.sin(rot),
                      inward[0] * math.sin(rot) + inward[1] * math.cos(rot)])
        t_cur = x["t_in"]
    else:
        calm(p, u, t_cur, T + 1)

    seg_t0 = np.array([s_[0] for s_ in segs])

    def ball_at(t):
        i = int(np.clip(np.searchsorted(seg_t0, t, side="right") - 1, 0, len(segs) - 1))
        t0, t1, kind, dat = segs[i]
        if kind == "line":
            a_, b_ = dat
            d0, d1 = S_at(t0), S_at(t1)
            f = 1.0 if d1 - d0 < 1e-9 else float(np.clip((S_at(t) - d0) / (d1 - d0), 0, 1))
            return a_ + (b_ - a_) * f
        if kind == "adv":
            x = dat[0]
            th = theta_adv(x, t)
            return np.array([math.cos(th), math.sin(th)]) * r_ball
        x, ra, rb, ts, going_out = dat
        f = float(np.clip((t - ts) / EXIT_T, 0, 1))
        f = f * f * (3 - 2 * f)
        th = x["theta0"] if going_out else theta_adv(x, ts)
        rr = ra + (rb - ra) * f
        return np.array([math.cos(th), math.sin(th)]) * rr

    # ── chaque anneau : instant où il traverse la balle → son ouverture y est alignée
    # après leur passage, tous les anneaux tournent ensemble (ω commun) → la traînée d'ouvertures
    # s'enroule en spirale derrière la balle ; avant, chacun a un décalage aléatoire qui se résorbe
    # pendant les SWING dernières secondes avant d'atteindre la balle (l'anneau « pivote » pour ouvrir).
    base_w = -(0.75 + 0.15 * rng.random()) * drift_dir   # sens inverse de la balle → bras courbe
    omega = np.full(n_rings, base_w)
    amp = rng.uniform(0.7, 2.6, n_rings) * np.where(rng.random(n_rings) < 0.5, -1, 1)
    t_cross = np.full(n_rings, np.inf)
    # rayon écran de l'anneau k : r0 + rho_k - P(t) ; il traverse la balle quand = r_ball
    target = rho - d_off
    idx = np.searchsorted(P, target)                # première image où P ≥ cible
    for k in range(n_rings):
        if idx[k] >= n_frames:
            continue
        f = idx[k]
        if f == 0:
            t_cross[k] = 0.0
            continue
        p0, p1 = P[f - 1], P[f]
        frac = 0.0 if p1 - p0 < 1e-9 else (target[k] - p0) / (p1 - p0)
        t_cross[k] = (f - 1 + frac) / fps
    phase = np.zeros(n_rings)
    half = np.zeros(n_rings)
    for k in range(n_rings):
        tk = t_cross[k]
        if np.isfinite(tk):
            q = ball_at(tk)
            th = math.atan2(q[1], q[0])
        else:
            th = rng.uniform(0, TAU)
            tk = 0.0
        phase[k] = _wrap(th - omega[k] * tk)
        # ouverture : assez large pour la balle, irrégulière (look « coup de pinceau »)
        half[k] = (ball_r + 10) / r_ball + rng.uniform(0.05, 0.42)

    # ── échantillons
    ball = []
    for fi in range(n_frames * SUB):
        q = ball_at(fi / (fps * SUB))
        ball.extend([round(float(q[0]), 1), round(float(q[1]), 1)])
    counter = [int(np.sum(t_cross > fi / fps)) for fi in range(n_frames)]
    outside = [[x["t_out"], x["t_in"] if x["t_in"] is not None else T + 5] for x in exits]
    return {
        "ball": ball, "sub": SUB, "P": np.round(P, 2).tolist(), "nRings": n_rings,
        "ringPhase": np.round(phase, 4).tolist(), "ringOmega": np.round(omega, 4).tolist(),
        "ringHalf": np.round(half, 4).tolist(),
        "ringAmp": np.round(amp, 4).tolist(), "swing": SWING,
        "ringCross": [round(float(t), 4) if np.isfinite(t) else 1e9 for t in t_cross],
        "doors": [[round(t, 4), round(a_, 4)] for (t, a_) in doors],
        "outside": outside, "counter": counter, "totalRings": n_rings,
        "exits": [{k: v for k, v in x.items()} for x in exits],
    }
