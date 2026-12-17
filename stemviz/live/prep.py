"""Préparation des morceaux en arrière-plan (processus séparé, priorité basse, Demucs sur CUDA).

Réutilise exactement le traitement du générateur vidéo (template 1) :
décodage → Demucs (cache partagé work/<morceau>/stems) → correction 808 → choix du passage →
mixage progressif → données audio-réactives → physique. Le résultat (« paquet ») est mis en cache
permanent dans live_cache/<morceau>/<clé>/ ; il n'est jamais recalculé tant que les réglages
d'extrait ne changent pas.
"""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import sys
import time
import traceback
from pathlib import Path

PREP_VERSION = 1


def package_key(params: dict) -> str:
    raw = json.dumps({"v": PREP_VERSION, **params}, sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


def package_dir(cache_dir: Path, track_id: str, key: str) -> Path:
    return Path(cache_dir) / "tracks" / track_id / key


def package_ready(cache_dir: Path, track_id: str, key: str) -> bool:
    return (package_dir(cache_dir, track_id, key) / "meta.json").exists()


def _lower_priority():
    try:
        import psutil

        p = psutil.Process()
        if os.name == "nt":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10)
    except Exception:
        pass


def prepare_package(root: Path, cache_dir: Path, track: dict, params: dict, key: str, lrc: str | None):
    """Prépare un morceau (bloquant). Retourne le dossier du paquet."""
    sys.path.insert(0, str(root))
    import numpy as np  # noqa: F401
    import soundfile as sf

    import generate as G
    from pipeline import separation
    from pipeline.config import load_config

    src = Path(track["path"])
    out = package_dir(cache_dir, track["id"], key)
    tmp = out.with_name(out.name + ".tmp")
    tmp.mkdir(parents=True, exist_ok=True)

    cfg = load_config(root / "config.yaml")
    cfg.update({
        "template": "stems",
        "pre_drop_duration": float(params["pre_drop"]),
        "post_drop_min": float(params["post_drop"]),
        "target_duration": float(params["target"]),
        "seed": int(params.get("seed", 7)),
        "bg_video": track.get("clip"),   # clip officiel → affiché en transparence en fond
    })
    fps = int(cfg["fps"])
    job = G.slugify(src.stem)
    work = root / "work" / job
    work.mkdir(parents=True, exist_ok=True)
    wav = work / "source.wav"
    G.decode(src, wav)
    full, sr = sf.read(wav, dtype="float32", always_2d=True)
    full = full.T
    duration = full.shape[1] / sr
    sep = params.get("separation") or {}
    model = sep.get("model") or cfg["demucs_model"]
    offset = 0.0
    full_stems = root / "work" / job / "stems"
    if sep.get("excerpt_only", True) and not (full_stems / "vocals.wav").exists():
        # n'envoie dans Demucs que l'extrait utile (≈ 3× plus rapide qu'un morceau entier)
        from pipeline import analysis

        a, b = analysis.quick_window(full, sr, float(params["pre_drop"]), float(params["post_drop"]) + 2)
        offset = a
        full = full[:, int(a * sr):int(b * sr)]
        duration = full.shape[1] / sr
        stem_dir = root / "work" / job / f"stems_{model}_{int(a * 10)}_{int(b * 10)}"
        print(f"  · extrait seul : {a:.1f}s → {b:.1f}s ({duration:.0f}s envoyées à Demucs)", flush=True)
    else:
        stem_dir = full_stems if model == cfg["demucs_model"] else root / "work" / job / f"stems_{model}"
    t_sep = time.time()
    stems = separation.separate(full, sr, stem_dir, model, cfg["device"], None,
                                precision=sep.get("precision", "fp32"), overlap=float(sep.get("overlap", 0.25)))
    sep_s = time.time() - t_sep
    stems, _ = separation.fix_808(stems, sr)
    data, n_frames, tl = G.build_stems_job(src, cfg, job, tmp, full, sr, duration, stems, fps, wav,
                                           time_offset=offset)

    # paroles synchronisées (.lrc à côté du fichier audio) → seulement la fenêtre jouée
    lyrics = []
    if lrc:
        from .library import parse_lrc

        for t, text in parse_lrc(Path(lrc)):
            rel = t - (offset + tl.start)
            if -10 <= rel <= (tl.end - tl.start) + 2:
                lyrics.append([round(rel, 3), text])
    data["lyrics"] = lyrics
    data["cta"] = {"text": "", "sub": ""}  # le HUD du live remplace l'appel à l'action
    data["live"] = {"track_id": track["id"], "artist": track["artist"], "title": track["title"],
                    "key": key, "duration": n_frames / fps}
    with open(tmp / "data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    meta = {"track_id": track["id"], "key": key, "params": params, "prepared_at": time.time(),
            "duration": n_frames / fps, "drop": offset + tl.drop, "start": offset + tl.start, "tempo": tl.tempo,
            "excerpt_offset": offset, "separation_s": round(sep_s, 2), "model": model,
            "has_cover": bool(data.get("cover")), "lyrics": len(lyrics), "has_bg": bool(data.get("bg"))}
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    if out.exists():
        import shutil

        shutil.rmtree(out)
    tmp.rename(out)
    return out


def worker_main(in_q: mp.Queue, out_q: mp.Queue, root: str, cache_dir: str, log_path: str):
    """Boucle du processus de préparation."""
    _lower_priority()
    log = open(log_path, "a", buffering=1, encoding="utf-8")
    sys.stdout = log
    sys.stderr = log
    try:
        import torch

        torch.set_num_threads(max(2, (os.cpu_count() or 4) // 3))  # laisse du CPU au rendu
        out_q.put({"type": "worker", "status": "ready",
                   "device": "cuda" if torch.cuda.is_available() else "cpu",
                   "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None})
    except Exception as e:  # pragma: no cover
        out_q.put({"type": "worker", "status": "ready", "device": "cpu", "gpu": None, "warn": str(e)})
    while True:
        job = in_q.get()
        if job is None:
            break
        t0 = time.time()
        out_q.put({"type": "job", "status": "started", **{k: job[k] for k in ("track_id", "key")}})
        try:
            print(f"\n=== préparation {job['track_id']} ({job['key']}) ===", flush=True)
            prepare_package(Path(root), Path(cache_dir), job["track"], job["params"], job["key"], job.get("lrc"))
            out_q.put({"type": "job", "status": "done", "track_id": job["track_id"], "key": job["key"],
                       "elapsed": round(time.time() - t0, 1)})
        except Exception as e:
            traceback.print_exc()
            out_q.put({"type": "job", "status": "error", "track_id": job["track_id"], "key": job["key"],
                       "error": f"{type(e).__name__}: {e}", "elapsed": round(time.time() - t0, 1)})


class Preparer:
    """Côté serveur : file de préparation + processus de travail (relancé automatiquement s'il meurt)."""

    def __init__(self, root: Path, cache_dir: Path):
        self.root, self.cache_dir = root, cache_dir
        self.ctx = mp.get_context("spawn")
        self.in_q = self.ctx.Queue()
        self.out_q = self.ctx.Queue()
        self.proc = None
        self.inflight: dict | None = None      # job en cours
        self.pending: list[dict] = []          # jobs en attente (ordre de priorité)
        self.info = {"device": None, "gpu": None, "status": "starting"}
        self.start()

    def start(self):
        log = self.cache_dir / "prep.log"
        self.proc = self.ctx.Process(target=worker_main, daemon=True,
                                     args=(self.in_q, self.out_q, str(self.root), str(self.cache_dir), str(log)))
        self.proc.start()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.is_alive()

    def restart(self):
        try:
            if self.proc and self.proc.is_alive():
                self.proc.kill()
        except Exception:
            pass
        self.in_q = self.ctx.Queue()
        self.out_q = self.ctx.Queue()
        self.start()

    def busy_with(self, track_id: str, key: str) -> bool:
        j = self.inflight
        return bool(j and j["track_id"] == track_id and j["key"] == key)

    def queued(self, track_id: str, key: str) -> bool:
        return any(j["track_id"] == track_id and j["key"] == key for j in self.pending)

    def request(self, track: dict, params: dict, key: str, lrc: str | None, priority: bool = False,
                force: bool = False):
        if (package_ready(self.cache_dir, track["id"], key) and not force) or self.busy_with(track["id"], key):
            return
        self.pending = [j for j in self.pending if not (j["track_id"] == track["id"] and j["key"] == key)]
        job = {"track_id": track["id"], "key": key, "track": track, "params": params, "lrc": lrc}
        if priority:
            self.pending.insert(0, job)
        else:
            self.pending.append(job)

    def reprioritize(self, order: list[tuple[str, str]]):
        rank = {k: i for i, k in enumerate(order)}
        self.pending.sort(key=lambda j: rank.get((j["track_id"], j["key"]), 10_000))

    def pump(self) -> list[dict]:
        """À appeler régulièrement : envoie le prochain job, récupère les événements."""
        events = []
        while True:
            try:
                ev = self.out_q.get_nowait()
            except Exception:
                break
            if ev.get("type") == "worker":
                self.info.update(device=ev.get("device"), gpu=ev.get("gpu"), status="ready")
            elif ev.get("type") == "job" and ev["status"] in ("done", "error"):
                self.inflight = None
            events.append(ev)
        if not self.alive():
            events.append({"type": "worker", "status": "crashed"})
            if self.inflight:
                events.append({"type": "job", "status": "error", "track_id": self.inflight["track_id"],
                               "key": self.inflight["key"], "error": "processus de préparation interrompu"})
            self.inflight = None
            self.restart()
        if self.inflight is None and self.pending:
            self.inflight = self.pending.pop(0)
            self.inflight["sent_at"] = time.time()
            self.in_q.put(self.inflight)
        return events

    def stop(self):
        try:
            self.in_q.put(None)
            self.proc.join(timeout=3)
            if self.proc.is_alive():
                self.proc.kill()
        except Exception:
            pass
