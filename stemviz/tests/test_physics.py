"""Vérifie que la balle s'échappe pile à la transition, par la brèche, et ne rebondit jamais dans le vide."""
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import physics  # noqa: E402

LAYOUT = dict(radii=[190, 278, 366, 454, 542], ball_r=9.0, ring_w=4.0, gap_half=0.36)


def angdist(a, b):
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def check(sim, transitions, fps, gap_half):
    ball = np.array(sim["ball"]).reshape(-1, 2)
    sub = sim["sub"]
    for i, r in enumerate(sim["rings"]):
        T = r["escape"]
        assert abs(T - transitions[i]) < 1e-9
        # position à l'instant de l'évasion : sur le cercle, dans la brèche
        idx = int(round(T * fps * sub))
        p = ball[idx]
        dist = np.hypot(*p)
        Rc = r["radius"] - LAYOUT["ring_w"] / 2 - LAYOUT["ball_r"]
        assert abs(dist - Rc) < 8, f"anneau {i}: balle à {dist:.1f}px du centre au lieu de {Rc}"
        gap = r["phase"] + r["omega"] * T
        assert angdist(math.atan2(p[1], p[0]), gap) < gap_half, f"anneau {i}: évasion hors brèche"
        # aucun rebond précédent dans la brèche
        for tb in r["bounces"]:
            q = ball[int(round(tb * fps * sub))]
            assert angdist(math.atan2(q[1], q[0]), r["phase"] + r["omega"] * tb) > gap_half, \
                f"anneau {i}: rebond dans le vide à t={tb:.2f}"
        # la balle reste à l'intérieur de l'anneau pendant son étape
        start = 0 if i == 0 else transitions[i - 1]
        seg = ball[int(start * fps * sub) + 2: idx - 1]
        assert np.all(np.hypot(seg[:, 0], seg[:, 1]) <= Rc + 1.5), f"anneau {i}: balle sortie trop tôt"


def check_breaker(d):
    """Template 2 (tunnel) : chaque fois qu'une ligne d'anneau chevauche la balle, la balle est
    dans l'ouverture de cet anneau ; compteur décroissant jusqu'à 0."""
    c = d["counter"]
    assert all(a >= b for a, b in zip(c, c[1:])), "le compteur remonte"
    assert c[-1] == 0, "le tunnel doit être terminé à la fin"
    L = d["layout"]
    ball = np.array(d["ball"]).reshape(-1, 2)
    sub, fps = d["sub"], d["fps"]
    P = np.asarray(d["P"])
    rho = (np.arange(d["nRings"]) + 1) * L["spacing"]
    bad = 0
    for i in range(len(ball)):
        t = i / (fps * sub)
        f = min(int(t * fps), len(P) - 1)
        x, y = ball[i]
        r = math.hypot(x, y)
        if r < L["innerRadius"] + 4:
            continue
        # sortie / rentrée : la porte ouvre aussi les anneaux entre le rond et la balle
        if r < L["innerRadius"] + L["ballOffset"] + L["ballRadius"] + 6 and any(
                td - 0.1 <= t <= td + 0.3 for td, _ in d["doors"]):
            continue
        rr = L["innerRadius"] + rho - P[f]
        for k in np.nonzero(np.abs(rr - r) < L["ballRadius"] * 0.6)[0]:
            xx = min(max((d["ringCross"][k] - t) / d["swing"], 0), 1)
            ang = d["ringPhase"][k] + d["ringOmega"][k] * t + d["ringAmp"][k] * xx * xx * (3 - 2 * xx)
            dd = abs((math.atan2(y, x) - ang + math.pi) % (2 * math.pi) - math.pi)
            if dd > d["ringHalf"][k]:
                bad += 1
    assert bad == 0, f"{bad} échantillons où la balle touche la partie pleine d'un anneau"


def test_synthetic():
    fps, n = 60, 60 * 34
    rng = np.random.default_rng(0)
    level = np.clip(0.5 + 0.3 * np.sin(np.arange(n) / 20) + rng.normal(0, 0.1, n), 0, 1.4)
    for seed in range(12):
        tr = [3.6, 7.4, 11.2, 15.0, 20.6]
        sim = physics.simulate(LAYOUT["radii"], LAYOUT["ball_r"], LAYOUT["ring_w"], LAYOUT["gap_half"],
                               tr, level, fps, n, 1250.0, seed)
        check(sim, tr, fps, LAYOUT["gap_half"])


def test_generated_jobs():
    for data_path in (ROOT / "remotion" / "public" / "jobs").glob("*/data.json"):
        d = json.loads(data_path.read_text(encoding="utf-8"))
        if d.get("template") == "breaker":
            check_breaker(d)
            continue
        check({"ball": d["ball"], "sub": d["ballSub"], "rings": d["rings"]},
              d["timeline"]["transitions"], d["fps"], d["layout"]["gapHalf"])


if __name__ == "__main__":
    test_synthetic()
    test_generated_jobs()
    print("OK")
