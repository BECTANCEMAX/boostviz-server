#!/usr/bin/env python3
"""StemViz — template 3 « QUIZ » : devine le son.

Chaque manche : un extrait du refrain joue, 4 titres sont proposés (A/B/C/D) avec un compte
à rebours, puis la bonne réponse s'allume (pochette / clip en fond). Fin : « T'as eu combien ? ».

Usage :
    python quiz.py --artist Werenoi                 # prend les sons de l'artiste dans input/, library/, clips/
    python quiz.py son1.mp3 son2.mp3 ...            # sons précis
Options : --rounds 5  --listen 5  --reveal 2.5  --seed 3  --at "Pyramide=63.2"  --extra "Jamal"
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from generate import AUDIO_EXT, REMOTION, SR, render, slugify, step  # noqa: E402
from pipeline import analysis, bgclip, cover, mixing, palette, songinfo  # noqa: E402
from pipeline.config import load_config  # noqa: E402

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm"}
DEFAULT_ACCENT = "#4DF3FF"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def short_title(title: str) -> str:
    """« Pyramide (ft. Damso) » → « Pyramide » : le titre seul, pour les réponses."""
    import re

    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    t = re.split(r"\s+(?:ft\.?|feat\.?|featuring|x)\s+", t, flags=re.I)[0]
    return t.strip(" -") or title


def collect(artist: str | None, files: list[Path]) -> list[dict]:
    """Une entrée par morceau (dédoublonnée par titre) : audio + clip éventuel."""
    srcs = list(files)
    if not srcs:
        for d in ("input", "library", "clips"):
            p = ROOT / d
            if p.exists():
                srcs += sorted(x for x in p.rglob("*") if x.suffix.lower() in AUDIO_EXT | VIDEO_EXT)
    songs: dict[str, dict] = {}
    for p in srcs:
        info = songinfo.song_info(p)
        if not info.get("title") or "a-nommer" in p.parts or norm(info["title"]).startswith("inconnu"):
            continue   # morceaux pas encore identifiés : pas de bonne réponse possible
        if artist and norm(artist) not in norm(info.get("artist", "") + " " + p.stem):
            continue
        key = norm(short_title(info["title"]))
        e = songs.setdefault(key, {"title": short_title(info["title"]), "artist": info.get("artist", ""),
                                   "audio": None, "clip": None})
        if p.suffix.lower() in VIDEO_EXT:
            e["clip"] = e["clip"] or p
        elif p.suffix.lower() in AUDIO_EXT and (e["audio"] is None or p.parent.name == "input"):
            e["audio"] = p
    for e in songs.values():          # pas d'audio séparé → on prend la bande-son du clip
        if e["audio"] is None and e["clip"] is not None:
            e["audio"] = e["clip"]
    return [e for e in songs.values() if e["audio"] is not None]


def decode(src: Path, cache: Path) -> np.ndarray:
    wav = cache / (slugify(src.stem) + ".wav")
    if not wav.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
                        "-c:a", "pcm_f32le", str(wav)], check=True)
    x, _ = sf.read(wav, dtype="float32", always_2d=True)
    return x.T


def hook_time(mix: np.ndarray, listen: float, reveal: float) -> float:
    """Début de l'extrait = le REFRAIN : la partie la plus répétée du morceau (similarité
    harmonique sur ~8 s) et la plus forte, calée sur un temps fort."""
    import librosa

    y = librosa.resample(mix.mean(0), orig_sr=SR, target_sr=22050)
    sr = 22050
    dur = len(y) / sr
    need = listen + reveal + 1
    if dur < need + 10:
        return 0.0
    hop = 512
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    blk = int(round(0.5 * sr / hop))                       # blocs de 0,5 s
    nb = chroma.shape[1] // blk
    C = chroma[:, :nb * blk].reshape(12, nb, blk).mean(2).T
    E = rms[:nb * blk].reshape(nb, blk).mean(1)
    wl = 16                                                # fenêtre de 8 s
    n = nb - wl
    V = np.stack([C[i:i + wl].ravel() for i in range(n)])
    V = V - V.mean(1, keepdims=True)
    V /= np.linalg.norm(V, axis=1, keepdims=True) + 1e-9
    sim = V @ V.T
    for i in range(n):                                     # ignorer le voisinage immédiat
        sim[i, max(0, i - wl):i + wl] = -1
    rep = np.sort(sim, axis=1)[:, -2:].mean(1)            # répété au moins 2 fois ailleurs
    loud = np.array([E[i:i + wl].mean() for i in range(n)])
    loud /= loud.max() + 1e-9
    score = np.clip(rep, 0, 1) ** 2 * loud ** 1.5
    lo, hi = int(0.06 * dur * 2), int((dur - need) * 2)
    score[:lo] = -1
    score[hi:] = -1
    t = float(np.argmax(score) * 0.5)
    # caler sur le temps le plus proche
    _, beats = librosa.beat.beat_track(y=y, sr=sr, hop_length=hop, units="time")
    if len(beats):
        t = float(beats[np.argmin(np.abs(beats - t))])
    return float(min(max(0.0, t), dur - need))


def thumb_for(song: dict | None, artist: str, pub: Path, name: str, photo: Path | None) -> str | None:
    """Image d'une réponse : pochette → image du clip → photo de l'artiste (assets/<Artiste>.png)."""
    dst = pub / name
    vf = "crop='min(iw,ih)':'min(iw,ih)',scale=512:512:flags=lanczos"
    try:
        if song:
            img, _ = cover.find_cover(song["audio"]) if song["audio"].suffix.lower() in AUDIO_EXT else (None, "")
            if img:
                cover.export_cover(img, dst, size=512)
                return name
            if song["clip"]:
                d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(song["clip"])], capture_output=True, text=True).stdout or 0)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{d * 0.35:.2f}", "-i", str(song["clip"]),
                                "-frames:v", "1", "-vf", vf, str(dst)], check=True)
                return name
        if photo and photo.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(photo), "-frames:v", "1", "-vf",
                            vf.replace("crop='min(iw,ih)':'min(iw,ih)'", "crop='min(iw,ih)':'min(iw,ih)':(iw-min(iw,ih))/2:0"),
                            str(dst)], check=True)
            return name
    except Exception as e:
        print(f"  ⚠ image ignorée pour {name} ({e})")
    return None


def blip(freq: float, dur: float, amp: float, decay: float) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    env = np.exp(-t / decay) * np.clip(t / 0.003, 0, 1)
    return (amp * env * (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t))).astype(np.float32)


def add(dst: np.ndarray, x: np.ndarray, at: float):
    i = int(at * SR)
    x = x if x.ndim == 2 else np.tile(x, (2, 1))
    n = min(x.shape[1], dst.shape[1] - i)
    if n > 0:
        dst[:, i:i + n] += x[:, :n]


def spectrum(audio: np.ndarray, fps: int, n_frames: int, bands: int = 48):
    """Spectre log par image (0..100), niveau et grosse caisse — pour le visualiseur."""
    mono = audio.mean(0)
    hop = SR / fps
    win = 4096
    freqs = np.fft.rfftfreq(win, 1 / SR)
    edges = np.geomspace(40, 14000, bands + 1)
    idx = [np.where((freqs >= edges[i]) & (freqs < edges[i + 1]))[0] for i in range(bands)]
    w = np.hanning(win).astype(np.float32)
    spec = np.zeros((n_frames, bands), np.float32)
    low = np.zeros(n_frames, np.float32)
    lvl = np.zeros(n_frames, np.float32)
    pad = np.pad(mono, (win, win))
    for f in range(n_frames):
        c = int(f * hop) + win
        seg = pad[c - win // 2:c + win // 2] * w
        m = np.abs(np.fft.rfft(seg))
        spec[f] = [m[i].mean() if len(i) else 0 for i in idx]
        low[f] = m[(freqs > 35) & (freqs < 140)].mean()
        lvl[f] = np.sqrt(np.mean(seg ** 2))
    spec = np.log1p(spec * 8)
    spec /= np.percentile(spec, 98, axis=0, keepdims=True) + 1e-6
    spec = np.clip(spec, 0, 1.15)
    # lissage temporel (attaque rapide, relâche lente)
    for f in range(1, n_frames):
        spec[f] = np.maximum(spec[f], spec[f - 1] * 0.86)
    lvl /= np.percentile(lvl, 97) + 1e-9
    onset = np.maximum(0, np.diff(low, prepend=low[0]))
    onset /= np.percentile(onset, 99) + 1e-9
    kick = np.zeros(n_frames, np.float32)
    for f in range(n_frames):
        kick[f] = max(min(1.0, onset[f]) if onset[f] > 0.35 else 0.0, kick[f - 1] * 0.82 if f else 0)
    q = lambda a: np.round(np.clip(a, 0, 1.2) * 100).astype(int).tolist()  # noqa: E731
    return {"spec": [q(r) for r in spec], "level": q(lvl), "kick": q(kick)}


def main():
    ap = argparse.ArgumentParser(description="Template 3 — quiz « devine le son »")
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--artist", help="ne garder que les sons de cet artiste (ex. Werenoi)")
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--listen", type=float, default=8.0, help="durée d'écoute avant la réponse (s)")
    ap.add_argument("--reveal", type=float, default=3.4, help="durée d'affichage de la réponse (s)")
    ap.add_argument("--outro", type=float, default=3.2)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--at", action="append", default=[], help='début forcé d\'un extrait : "Titre=63.2"')
    ap.add_argument("--extra", action="append", default=[], help="titre leurre supplémentaire (sans audio)")
    ap.add_argument("--photo", type=Path, help="photo de l'artiste (défaut : assets/<Artiste>.png)")
    ap.add_argument("--title", help='titre en haut (défaut « DEVINE LE SON »)')
    ap.add_argument("--out", type=Path)
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    t_all = time.time()
    cfg = load_config(ROOT / "config.yaml")
    fps, W, H = int(cfg["fps"]), int(cfg["width"]), int(cfg["height"])
    rng = random.Random(args.seed)

    step("Sons disponibles")
    songs = collect(args.artist, args.files)
    for s in songs:
        print(f"  · {s['title']:<22} audio={s['audio'].name}" + (f" · clip={s['clip'].name}" if s["clip"] else ""))
    if len(songs) < 2:
        sys.exit("❌ il faut au moins 2 sons pour un quiz")
    n_rounds = min(args.rounds, len(songs))
    if n_rounds < args.rounds:
        print(f"  ⚠ seulement {len(songs)} sons → {n_rounds} manches")
    pool_titles = [s["title"] for s in songs] + [t for t in args.extra if norm(t) not in {norm(s['title']) for s in songs}]
    if len(pool_titles) < 4:
        print("  ⚠ moins de 4 titres : certaines questions auront moins de 4 choix")
    picked = rng.sample(songs, n_rounds)
    artist = args.artist or (picked[0]["artist"] if len({s["artist"] for s in picked}) == 1 else "")
    job = "quiz-" + slugify(artist or "mix")
    pub = REMOTION / "public" / "jobs" / job
    pub.mkdir(parents=True, exist_ok=True)
    for old in pub.glob("r*_*"):  # r0_cover, r_thumb_…
        old.unlink()
    cache = ROOT / "work" / "quiz"
    cache.mkdir(parents=True, exist_ok=True)
    out_mp4 = args.out or ROOT / "output" / f"{job}.mp4"
    photo = args.photo or next((p for ext in (".png", ".jpg", ".jpeg", ".webp")
                                for p in [ROOT / "assets" / f"{artist}{ext}"] if p.exists()), None)
    by_title = {norm(s_["title"]): s_ for s_ in songs}
    thumbs: dict[str, str | None] = {}
    for t in pool_titles:
        thumbs[norm(t)] = thumb_for(by_title.get(norm(t)), artist, pub, f"r_thumb_{slugify(t)}.png", photo)
    forced = {norm(k): float(v) for k, v in (a.rsplit("=", 1) for a in args.at)}

    L, R = args.listen, args.reveal
    round_len = L + R
    total = n_rounds * round_len + args.outro
    n_frames = int(round(total * fps))
    audio = np.zeros((2, int(total * SR) + SR), np.float32)
    # positions de la bonne réponse équilibrées sur A/B/C/D
    slots = [i % 4 for i in range(n_rounds)]
    rng.shuffle(slots)

    rounds = []
    step("Extraits, réponses, pochettes")
    for i, s in enumerate(picked):
        mix = decode(s["audio"], cache)
        h = forced.get(norm(s["title"]), None)
        if h is None:
            h = hook_time(mix, L, R)
        t0 = i * round_len
        seg_len = round_len + (args.outro if i == n_rounds - 1 else 0) + 0.15
        a = int(h * SR)
        seg = mixing._pad(mix[:, a:a + int(seg_len * SR)], int(seg_len * SR)).copy()
        seg /= np.sqrt(np.mean(seg ** 2)) + 1e-9          # même volume pour chaque extrait
        seg *= 0.16
        n = seg.shape[1]
        ramp = np.ones(n, np.float32)
        k = int(0.04 * SR)
        ramp[:k] = np.linspace(0, 1, k)
        fo = int((1.6 if i == n_rounds - 1 else 0.12) * SR)
        ramp[-fo:] *= np.linspace(1, 0, fo) ** 2
        add(audio, seg * ramp, t0)
        # SFX : tic-tac des 3 dernières secondes, carillon à la réponse
        for k_ in range(3, 0, -1):
            add(audio, blip(1500 if k_ > 1 else 1900, 0.09, 0.22, 0.018), t0 + L - k_)
        chime = blip(880, 0.7, 0.20, 0.22)
        chime[int(0.09 * SR):] += blip(1320, 0.7 - 0.09, 0.20, 0.25)[:len(chime) - int(0.09 * SR)]
        add(audio, chime, t0 + L)

        others = [t for t in pool_titles if norm(t) != norm(s["title"])]
        wrong = rng.sample(others, min(3, len(others)))
        choices = wrong[:]
        choices.insert(min(slots[i], len(wrong)), s["title"])
        answer = choices.index(s["title"])

        cov_name, accent = None, DEFAULT_ACCENT
        img, origin = cover.find_cover(s["audio"]) if s["audio"].suffix.lower() in AUDIO_EXT else (None, "aucune")
        if img:
            cov_name = f"r{i}_cover.png"
            cover.export_cover(img, pub / cov_name)
            accent = palette.cover_palette(pub / cov_name).get("vivid") or DEFAULT_ACCENT
        clip_name = None
        if s["clip"]:
            try:
                wav = cache / (slugify(s["audio"].stem) + ".wav")
                off = bgclip.audio_offset(s["clip"], wav, probe_at=max(20.0, h + 2)) if s["clip"] != s["audio"] else 0.0
                clip_name = f"r{i}_clip.mp4"
                bgclip.prepare(s["clip"], pub / clip_name, h + L + off, R + (args.outro if i == n_rounds - 1 else 0) + 0.3,
                               W, H, blur=1.2)
            except Exception as e:  # le clip est un bonus : on continue sans
                print(f"  ⚠ clip ignoré ({e})")
                clip_name = None
        print(f"  {i + 1}. {s['title']:<20} extrait {h:6.1f}s · réponse {'ABCD'[answer]} · "
              f"pochette {'oui' if cov_name else 'non'} · clip {'oui' if clip_name else 'non'}")
        rounds.append({
            "title": s["title"], "choices": choices, "answer": answer,
            "start": int(round(t0 * fps)), "reveal": int(round((t0 + L) * fps)),
            "end": int(round((t0 + round_len) * fps)), "hook": round(h, 2),
            "cover": cov_name or thumbs.get(norm(s["title"])), "clip": clip_name, "accent": accent,
            "thumbs": [thumbs.get(norm(c)) for c in choices],
        })

    step("Audio final + données du visualiseur")
    audio = audio[:, :int(total * SR)]
    audio = mixing._master(audio, SR)
    sf.write(pub / "audio.wav", audio.T, SR, subtype="PCM_16")
    feats = spectrum(audio, fps, n_frames)
    data = {
        "version": 1, "template": "quiz", "job": job, "fps": fps, "width": W, "height": H,
        "durationInFrames": n_frames, "artist": artist, "heading": args.title or "DEVINE LE SON",
        "rounds": rounds, "outroStart": int(round(n_rounds * round_len * fps)),
        "listenFrames": int(round(L * fps)), "seed": args.seed, "features": feats,
    }
    (pub / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (REMOTION / "public" / "jobs" / "latest.json").write_text(json.dumps({"job": job}), encoding="utf-8")
    print(f"  ✓ {total:.1f}s · {n_frames} images @ {fps} fps · {n_rounds} manches")
    if args.no_render:
        return
    step(f"Rendu vidéo Remotion (template 3 quiz) {W}×{H} @ {fps} fps")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    render(job, out_mp4, cfg, n_frames, comp="Quiz")
    print(f"\n✅ Terminé en {time.time() - t_all:.0f}s → {out_mp4}")


if __name__ == "__main__":
    main()
