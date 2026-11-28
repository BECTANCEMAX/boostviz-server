"""Template 2 : la balle vit dans le rond central (son étouffé). Sur un temps fort, le rond s'ouvre,
la balle sort et file à travers les ESPACES des anneaux autour (son au max), rebondit sur l'anneau
le plus éloigné atteint, revient… puis rentre dans le rond pile sur un temps (son étouffé à nouveau).

Les anneaux ne sont jamais cassés : chacun a 3 espaces et tourne ; sa rotation est légèrement
pilotée pour qu'un espace soit exactement sous la balle à chaque passage, et une partie pleine
là où elle rebondit. Tout est déterministe et précalculé ici.
"""
from __future__ import annotations

import math

import numpy as np

SUB = 4
GAPS = 3                    # espaces par anneau
TAU = 2 * math.pi


def _wrap(a):
    return (a + math.pi) % TAU - math.pi


# ───────────────────────────── calendrier musical ─────────────────────────────
def schedule(tl, stem_levels: dict, fps: int, fade_out: float, n_rings: int) -> list[dict]:
    """Sorties de la balle [{t_out, t_in, depth, final}] calées sur les 1ers temps de mesure."""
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
    bar = tl.bar
    # fin : la dernière sortie traverse tout et quitte l'écran, ~2,5 s avant la fin du fondu
    final_bar = max(i for i, d in enumerate(down) if d <= fade_out - 2.6 - bar)

    exits = []

    def add(i_out, i_in, final=False):
        e = e_between(down[i_out], down[min(i_in if i_in is not None else i_out + 2, len(down) - 1)])
        exits.append({"t_out": down[i_out], "t_in": down[i_in] if not final else None,
                      "energy": e, "final": final, "drop": i_out == jd})

    # avant le drop : intro étouffée, une petite sortie si l'intro est longue, retour avant le drop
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
    for x in exits:
        if x["final"] or x["drop"]:
            x["depth"] = n_rings - 1
        else:
            x["depth"] = int(np.clip(round(8 + 34 * x["energy"]), 6, n_rings - 2))
    return exits


# ───────────────────────────── simulation ─────────────────────────────
def _circle_hit(p, u, R, outside):
    """Distance le long de u jusqu'au cercle R (outside=True : point hors du cercle → entrée)."""
    b = float(p @ u)
    c = float(p @ p) - R * R
    disc = b * b - c
    if disc < 0:
        return None
    sq = math.sqrt(disc)
    s = (-b - sq) if outside else (-b + sq)
    return s if s > 1e-6 else None


def simulate(exits: list[dict], layout: dict, level: np.ndarray, fps: int, n_frames: int,
             seed: int) -> dict:
    rng = np.random.default_rng(seed + 303)
    r0, gap_r, ball_r, ring_w = layout["innerRadius"], layout["spacing"], layout["ballRadius"], layout["ringWidth"]
    N = layout["rings"]
    radii = [r0 + (k + 1) * gap_r for k in range(N)]          # anneaux extérieurs 1..N
    Rc = r0 - ring_w / 2 - ball_r - 1                          # rebond intérieur du rond
    R_face = r0 + ring_w / 2 + ball_r + 1                      # face extérieure du rond
    v0 = layout["ballSpeed"]
    dt = 1.0 / fps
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

    segs = []          # (t0, t1, p0, p1)
    crossings = []     # (t, ring_index 0..N-1, angle)  passage dans un espace
    solid = []         # (t, ring_index, angle)         rebond sur une partie pleine
    doors = []         # (t, angle, "out"/"in")         ouverture du rond central

    def emit_line(p0, p1, t0, t1):
        segs.append((t0, t1, p0.copy(), p1.copy()))

    def deviate(r, n, limit):
        for _ in range(10):
            d = rng.uniform(-0.3, 0.3)
            c, s = math.cos(d), math.sin(d)
            cand = np.array([c * r[0] - s * r[1], s * r[0] + c * r[1]])
            if limit(cand):
                return cand
        return r

    # ── phase « dans le rond » : rebonds, dernier impact pile à t_end (sur la porte)
    def calm(p, u, t0, t_end):
        nominal = max(S_at(t_end) - S_at(t0), 1e-6)
        pts, L = [], 0.0
        q, w = p.copy(), u.copy()
        while L < nominal * 2.4 + 4 * Rc and len(pts) < 300:
            s = _circle_hit(q, w, Rc, outside=False)
            L += s
            q = q + s * w
            n = q / np.linalg.norm(q)
            pts.append((L, q.copy(), w.copy()))
            r = w - 2 * (w @ n) * n
            w = deviate(r, n, lambda c_: c_ @ n < -0.35)
        n_best = min(range(len(pts)), key=lambda n: abs(math.log(max(pts[n][0] / nominal, 1e-3))))
        k = pts[n_best][0] / nominal
        prev_p, prev_t = p.copy(), t0
        for j in range(n_best + 1):
            tj = t_end if j == n_best else t_at(S_at(t0) + pts[j][0] / k)
            tj = min(max(tj, prev_t), t_end)
            emit_line(prev_p, pts[j][1], prev_t, tj)
            prev_p, prev_t = pts[j][1].copy(), tj
        return pts[n_best][1].copy(), pts[n_best][2].copy()   # point de sortie, direction

    # ── phase « dehors » : billard dans l'anneau [face du rond, anneau depth], retour à t_in
    def outside(p, u, t0, t_in, depth, final):
        R_out = radii[depth] - ring_w / 2 - ball_r - 1
        events = []     # (dist, kind, point, dir)
        q, w = p.copy(), u.copy()
        L = 0.0
        # on traverse le rond (porte) en sortant
        doors.append((t0, math.atan2(q[1], q[0]), "out"))
        if final:
            far = q + w * 2600
            return [(2600, "end", far, w)]
        budget = (S_at(t_in) - S_at(t0)) * 1.9 + 4 * R_out
        while L < budget and len(events) < 400:
            # vers l'extérieur → rebond sur R_out ; vers l'intérieur → face du rond
            going_out = q @ w > 0
            if going_out:
                s = _circle_hit(q, w, R_out, outside=False)
                kind = "outer"
            else:
                s = _circle_hit(q, w, R_face, outside=True)
                kind = "inner" if s is not None else None
                if s is None:   # trajectoire qui frôle sans toucher : va jusqu'au bord extérieur
                    s = _circle_hit(q, w, R_out, outside=False)
                    kind = "outer"
            L += s
            q = q + s * w
            n = q / np.linalg.norm(q)
            events.append((L, kind, q.copy(), w.copy()))
            r = w - 2 * (w @ n) * n
            if kind == "outer":
                # repart vers l'intérieur en visant le rond (paramètre d'impact < rayon du rond)
                w = deviate(r, n, lambda c_: (c_ @ n < -0.3) and abs(q[0] * c_[1] - q[1] * c_[0]) < R_face * 0.8)
            else:
                w = deviate(r, n, lambda c_: c_ @ n > 0.3)
        return events

    p = np.array([12.0, -25.0])
    a = rng.uniform(0, TAU)
    u = np.array([math.cos(a), math.sin(a)])
    t_cur = 0.0
    total_cross = 0
    for x in exits:
        # 1) dans le rond jusqu'à la sortie (porte qui s'ouvre sur le temps)
        q_exit, w_exit = calm(p, u, t_cur, x["t_out"])
        t0 = x["t_out"]
        events = outside(q_exit, w_exit, t0, x["t_in"], x["depth"], x["final"])
        if x["final"]:
            far = events[0][2]
            t_far = t0 + 2600 / (v0 * 1.4)
            emit_line(q_exit, far, t0, t_far)
            seg_pts = [(q_exit, far, t0, t_far)]
            x["depth_reached"] = N
        else:
            # choisit le retour (impact « inner » n°m) le plus proche de la vitesse nominale
            nominal = S_at(x["t_in"]) - S_at(t0)
            inner_idx = [i for i, e in enumerate(events) if e[1] == "inner"]
            m = min(inner_idx, key=lambda i: abs(math.log(max(events[i][0] / nominal, 1e-3))))
            k = events[m][0] / nominal
            seg_pts = []
            prev_p, prev_t = q_exit.copy(), t0
            for j in range(m + 1):
                tj = x["t_in"] if j == m else t_at(S_at(t0) + events[j][0] / k)
                tj = min(max(tj, prev_t), x["t_in"])
                emit_line(prev_p, events[j][2], prev_t, tj)
                seg_pts.append((prev_p.copy(), events[j][2].copy(), prev_t, tj))
                if j < m and events[j][1] == "outer":
                    solid.append((tj, x["depth"], math.atan2(events[j][2][1], events[j][2][0])))
                prev_p, prev_t = events[j][2].copy(), tj
            # 2) rentrée : la balle traverse le rond (porte) et continue dedans
            q_in = events[m][2]
            w_in = events[m][3]
            s_entry = _circle_hit(q_in, w_in, Rc, outside=True) or (R_face - Rc)
            q_inside = q_in + w_in * (s_entry + 0.5)
            t_inside = x["t_in"] + (s_entry + 0.5) / max(v0 * k, 1)
            # instant exact où la balle franchit le rond (rayon r0)
            s_r0 = _circle_hit(q_in, w_in, r0, outside=True) or 0.0
            doors.append((x["t_in"] + s_r0 / max(v0 * k, 1), math.atan2(q_in[1], q_in[0]), "in"))
            emit_line(q_in, q_inside, x["t_in"], t_inside)
            p, u, t_cur = q_inside, w_in.copy(), t_inside
            x["t_back"] = t_inside
        # passages dans les espaces : intersections de chaque segment avec chaque anneau
        for (a_, b_, ta, tb) in seg_pts:
            d = b_ - a_
            Ls = float(np.linalg.norm(d))
            if Ls < 1e-6:
                continue
            w = d / Ls
            for ki, R in enumerate(radii):
                for sgn in (-1, 1):
                    bb = float(a_ @ w)
                    cc = float(a_ @ a_) - R * R
                    disc = bb * bb - cc
                    if disc < 0:
                        continue
                    s = -bb + sgn * math.sqrt(disc)
                    if 1e-6 < s < Ls - 1e-6:
                        pt = a_ + w * s
                        if x["final"]:
                            tt = ta + (tb - ta) * s / Ls
                        else:  # même loi de vitesse que les échantillons de la balle
                            tt = t_at(S_at(ta) + (S_at(tb) - S_at(ta)) * s / Ls)
                        crossings.append((tt, ki, math.atan2(pt[1], pt[0])))
                        total_cross += 1
    if not exits[-1]["final"]:
        q_exit, w_exit = calm(p, u, t_cur, n_frames / fps + 1)

    # ── rotation des anneaux : vitesse de base + correction juste avant chaque passage
    # Espaces placés irrégulièrement (2 ou 3 par anneau) pour ne jamais former de « rayons ».
    base_w = [(0.18 + 0.5 * rng.random()) * (1 if k % 2 == 0 else -1) for k in range(N)]
    base_p = [rng.uniform(0, TAU) for _ in range(N)]
    gaps = []
    for k in range(N):
        n_g = 2 + int(rng.random() < 0.6)
        while True:
            g = sorted([0.0] + [rng.uniform(0.9, TAU - 0.9) for _ in range(n_g - 1)])
            if all(b - a >= 0.9 for a, b in zip(g, g[1:])) and TAU - g[-1] >= 0.9:
                break
        gaps.append(g)
    keys = [[] for _ in range(N)]
    cons = [(t, k, ang, "cross") for (t, k, ang) in crossings] + [(t, k, ang, "solid") for (t, k, ang) in solid]
    cons.sort()
    delta = [0.0] * N
    for (t, k, ang, kind) in cons:
        natural = base_p[k] + base_w[k] * t + delta[k]
        half = layout["gapHalfPx"] / radii[k]
        rel = [_wrap(ang - (natural + g)) for g in gaps[k]]   # balle vs chaque espace
        if kind == "cross":
            need = min(rel, key=abs)                            # espace le plus proche → sous la balle
        else:
            j = min(range(len(rel)), key=lambda i: abs(rel[i]))
            margin = half + (ball_r + 8) / radii[k]
            if abs(rel[j]) >= margin:
                continue                                        # déjà sur une partie pleine
            need = rel[j] - math.copysign(margin, rel[j]) if rel[j] != 0 else margin
        delta[k] += need
        keys[k].append([round(t, 4), round(delta[k], 4)])

    # ── échantillons de la balle
    seg_t0 = np.array([s[0] for s in segs])
    ball = []
    for fi in range(n_frames * SUB):
        t = fi / (fps * SUB)
        i = int(np.clip(np.searchsorted(seg_t0, t, side="right") - 1, 0, len(segs) - 1))
        t0, t1, a_, b_ = segs[i]
        d0, d1 = S_at(t0), S_at(t1)
        if t1 - t0 < 1e-9:
            f = 1.0
        elif d1 - d0 > 1e-9 and not (i == len(segs) - 1 and exits[-1]["final"]):
            f = float(np.clip((S_at(t) - d0) / (d1 - d0), 0, 1))
        else:
            f = float(np.clip((t - t0) / (t1 - t0), 0, 1))
        q = a_ + (b_ - a_) * f
        ball.extend([round(float(q[0]), 1), round(float(q[1]), 1)])

    # ── compteur : passages restants (arrive à 0 à la fin)
    cross_t = np.sort([c[0] for c in crossings])
    counter = [int(total_cross - np.searchsorted(cross_t, fi / fps, side="right")) for fi in range(n_frames)]

    outside_iv = [[x["t_out"], x.get("t_back", n_frames / fps + 5)] for x in exits]
    return {
        "ball": ball, "sub": SUB, "radii": radii,
        "ringBase": [[round(base_p[k], 4), round(base_w[k], 4)] for k in range(N)],
        "ringGaps": [[round(g, 4) for g in gs] for gs in gaps],
        "ringKeys": keys, "doors": [[round(t, 4), round(a, 4), k] for (t, a, k) in doors],
        "crossings": [[round(t, 4), k, round(a, 4)] for (t, k, a) in crossings],
        "outside": outside_iv, "counter": counter, "totalCross": total_cross,
        "exits": [{k: v for k, v in x.items()} for x in exits],
    }
