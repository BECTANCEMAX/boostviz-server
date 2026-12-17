#!/usr/bin/env python3
"""StemViz — génère une vidéo TikTok « décomposition de son » à partir d'une musique.

Usage :
    python generate.py                 # traite toutes les musiques nouvelles de ./input
    python generate.py chemin/son.mp3  # traite un fichier précis
Options utiles : --color "#7FD1FF"  --drop 63.5  --no-render  --config autre.yaml
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pipeline import analysis, features, mixing, physics, separation, songinfo, cover, palette, breaker, bgclip  # noqa: E402
from pipeline.config import load_config  # noqa: E402

AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".webm", ".mp4"}
SR = 44100
REMOTION = ROOT / "remotion"

# Mise en page (coordonnées 1080×1920) — partagée avec le rendu via data.json
LAYOUT = {
    "cx": 540, "cy": 1000,
    "radii": [190, 278, 366, 454, 542],
    "ringWidth": 4.0, "ballRadius": 9.0, "gapHalf": 0.36,
    "ballSpeed": 1250.0,   # balle rapide : plus de rebonds par étape (timing des étapes inchangé)
}


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()[:60] or "track"


def step(msg: str):
    print(f"\n▶ {msg}", flush=True)


def decode(src: Path, dst: Path):
    if dst.exists():
        return
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
                    "-c:a", "pcm_f32le", str(dst)], check=True)


def has_nvidia() -> bool:
    return shutil.which("nvidia-smi") is not None


def ffmpeg_has(encoder: str) -> bool:
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        return encoder in out
    except Exception:
        return False


def npx() -> str:
    exe = shutil.which("npx.cmd" if os.name == "nt" else "npx") or shutil.which("npx")
    if not exe:
        raise RuntimeError("Node.js / npx introuvable — installe Node 18+")
    return exe


def render(job: str, out_mp4: Path, cfg: dict, n_frames: int, comp: str = "StemViz"):
    if not (REMOTION / "node_modules").exists():
        step("Installation des dépendances Remotion (première fois)")
        subprocess.run([npx().replace("npx", "npm"), "install"], cwd=REMOTION, check=True)

    gl = cfg["gl"]
    if gl == "auto":
        gl = ("angle" if os.name == "nt" else "angle-egl") if has_nvidia() else None
    enc = cfg["video_encoder"]
    if enc == "auto":
        enc = "nvenc" if (has_nvidia() and ffmpeg_has("h264_nvenc")) else "x264"

    props = REMOTION / "public" / "jobs" / job / "props.json"
    props.write_text(json.dumps({"job": job}), encoding="utf-8")
    tmp = out_mp4.with_suffix(".prores.mov") if enc == "nvenc" else out_mp4
    cmd = [npx(), "remotion", "render", "src/index.ts", comp, str(tmp),
           f"--props={props}", "--overwrite", "--log=info"]
    if enc == "nvenc":
        cmd += ["--codec=prores", "--prores-profile=hq"]
    else:
        cmd += ["--codec=h264", f"--crf={cfg['crf']}", "--x264-preset=slow",
                "--audio-codec=aac", "--audio-bitrate=320k"]
    if gl:
        cmd.append(f"--gl={gl}")
    if cfg.get("concurrency"):
        cmd.append(f"--concurrency={cfg['concurrency']}")
    if os.environ.get("REMOTION_BROWSER"):
        cmd.append(f"--browser-executable={os.environ['REMOTION_BROWSER']}")
    print("  $ " + " ".join(cmd[1:]), flush=True)
    t0 = time.time()
    subprocess.run(cmd, cwd=REMOTION, check=True)
    if enc == "nvenc":
        print("  · encodage GPU NVENC", flush=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-c:v", "h264_nvenc",
                        "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "17", "-b:v", "0",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k",
                        "-movflags", "+faststart", str(out_mp4)], check=True)
        tmp.unlink(missing_ok=True)
    print(f"  ✓ rendu en {time.time() - t0:.0f}s ({n_frames / max(time.time() - t0, 1):.1f} img/s)")


def build_stems_job(src: Path, cfg: dict, job: str, pub: Path, full, sr: int, duration: float,
                    stems: dict, fps: int, wav: Path, time_offset: float = 0.0):
    """Template 1 : analyse, mixage progressif, données audio-réactives, physique, pochette.
    Écrit audio.wav (+ cover.png, bg.mp4) dans `pub` et retourne (data, n_frames, timeline).
    Partagé par le générateur vidéo et le mode LIVE."""
    pub.mkdir(parents=True, exist_ok=True)
    step("Analyse : BPM, temps forts, choix du passage")
    tl = analysis.choose_passage(cfg, duration, sr, full, stems)
    print(f"  ✓ {tl.tempo:.1f} BPM · mesure {tl.bar:.2f}s · passage {tl.start:.2f}s → {tl.end:.2f}s"
          f" · drop à {tl.drop:.2f}s")
    print("  ✓ transitions (s) : " + ", ".join(f"{t:.2f}" for t in tl.transitions))

    step("Mixage progressif 0/5 → 5/5")
    out_audio = mixing.build_mix(stems, full, sr, tl, cfg["muffle_cutoff"])
    sf.write(pub / "audio.wav", out_audio.T, sr, subtype="PCM_16")
    n_frames = int(round(out_audio.shape[1] / sr * fps))
    a = int(round(tl.start * sr))
    seg = {k: mixing._pad(v[:, a:a + out_audio.shape[1]], out_audio.shape[1]) for k, v in stems.items()}
    print(f"  ✓ {out_audio.shape[1] / sr:.2f}s · {n_frames} images @ {fps} fps")

    step("Extraction des données audio-réactives")
    feats = features.extract(out_audio, seg, sr, fps, n_frames, tl)

    step("Simulation de la balle et des particules")
    sim = physics.simulate(LAYOUT["radii"], LAYOUT["ballRadius"], LAYOUT["ringWidth"],
                           LAYOUT["gapHalf"], tl.transitions, feats.pop("_level"), fps, n_frames,
                           LAYOUT["ballSpeed"], int(cfg["seed"]))
    parts = physics.particles(sim["rings"], LAYOUT["gapHalf"], feats["onsets"], tl.transitions, fps,
                              n_frames, LAYOUT["radii"], int(cfg["seed"]))
    for i, r in enumerate(sim["rings"]):
        print(f"  · anneau {cfg['ring_labels'][i]:<9} {len(r['bounces']):>2} rebonds, "
              f"vitesse ×{r['k']:.2f}, brèche {r['omega']:+.2f} rad/s")
    print(f"  ✓ {len(parts)} particules")

    data = {
        "version": 1, "job": job, "title": src.stem,
        "fps": fps, "width": cfg["width"], "height": cfg["height"], "durationInFrames": n_frames,
        "accent": cfg["accent_color"], "titles": cfg["titles"], "labels": cfg["ring_labels"],
        "beatFx": float(cfg["beat_effects"]),
        "cta": {"text": cfg["cta_text"], "sub": cfg["cta_subtext"],
                "delay": cfg.get("cta_delay"), "pulse": bool(cfg.get("cta_pulse"))},
        "badge": cfg.get("badge"),
        "song": songinfo.song_info(src, cfg.get("song_name")) if cfg["show_song_name"] else None,
        "layout": LAYOUT,
        "timeline": {"tempo": tl.tempo, "bar": tl.bar, "start": tl.start, "drop": tl.drop,
                     "transitions": tl.transitions,
                     "transitionFrames": [int(round(t * fps)) for t in tl.transitions],
                     "fadeOutFrame": int(round((tl.end - tl.start) * fps))},
        "rings": sim["rings"], "ball": sim["ball"], "ballSub": sim["sub"],
        "particles": parts, "features": feats,
    }
    cover_name = None
    if cfg["show_cover"]:
        img, origin = cover.find_cover(src, cfg.get("cover"))
        if img:
            cover.export_cover(img, pub / "cover.png")
            cover_name = "cover.png"
        print(f"  · pochette : {origin}")
    data["cover"] = cover_name
    pal = palette.cover_palette(pub / "cover.png") if cover_name else None
    data["palette"] = pal["colors"] if pal else None
    ball = cfg["ball_color"]
    if ball == "auto":
        ball = (pal or {}).get("vivid") or "#4DF3FF"
    data["ballColor"] = ball
    print(f"  · couleurs : balle {ball} · visualiseur {data['palette'] or 'couleur des effets'}")
    data["coverShape"] = cfg["cover_shape"]
    data["bg"] = None
    if not cfg.get("bg_video"):
        # clip déposé dans clips/ avec le même nom que la musique → utilisé automatiquement
        for ext in (".mp4", ".mov", ".mkv", ".webm"):
            if (ROOT / "clips" / (src.stem + ext)).exists():
                cfg = dict(cfg, bg_video=str(ROOT / "clips" / (src.stem + ext)))
                break
    if cfg.get("bg_video"):
        vid = Path(cfg["bg_video"])
        off = bgclip.audio_offset(vid, wav)
        # time_offset : quand seul un extrait du morceau a été traité (mode LIVE), position de l'extrait
        bgclip.prepare(vid, pub / "bg.mp4", time_offset + tl.start + off, n_frames / fps + 0.5,
                       cfg["width"], cfg["height"])
        data["bg"] = {"src": "bg.mp4", "opacity": float(cfg.get("bg_opacity") or 0.32)}
        print(f"  · clip en fond : {vid.name} (décalage {off:+.2f}s)")
    return data, n_frames, tl


def process(src: Path, cfg: dict, args) -> Path:
    breaker_mode = cfg.get("template") == "breaker"
    job = slugify(src.stem) + ("-breaker" if breaker_mode else "")
    work = ROOT / "work" / job
    work.mkdir(parents=True, exist_ok=True)
    pub = REMOTION / "public" / "jobs" / job
    pub.mkdir(parents=True, exist_ok=True)
    out_mp4 = ROOT / "output" / f"{job}.mp4"
    fps = int(cfg["fps"])
    t_all = time.time()
    if cfg["show_song_name"]:
        info = songinfo.song_info(src, cfg.get("song_name"))
        print(f"  nom affiché : {info['artist']} — {info['title']}")
    print(f"\n════════ {src.name} → output/{out_mp4.name} ════════")

    step("Décodage audio")
    wav = work / "source.wav"
    decode(src, wav)
    full, sr = sf.read(wav, dtype="float32", always_2d=True)
    full = full.T
    duration = full.shape[1] / sr
    print(f"  ✓ {duration:.1f}s, {sr} Hz")

    step("Séparation des instruments (Demucs)")
    repo = Path(os.environ["STEMVIZ_DEMUCS_REPO"]) if os.environ.get("STEMVIZ_DEMUCS_REPO") else \
        (ROOT / "models" if (ROOT / "models").exists() else None)
    # pistes séparées partagées entre les deux templates
    stems = separation.separate(full, sr, ROOT / "work" / slugify(src.stem) / "stems",
                                cfg["demucs_model"], cfg["device"], repo)
    stems, moved = separation.fix_808(stems, sr)
    if moved:
        print("  · basse quasi vide : la 808 (graves de la batterie) est basculée dans la basse")

    if breaker_mode:
        return process_breaker(src, cfg, args, job, work, pub, out_mp4, full, sr, duration, stems, fps, t_all)

    data, n_frames, tl = build_stems_job(src, cfg, job, pub, full, sr, duration, stems, fps, wav)
    (REMOTION / "public" / "jobs" / "latest.json").write_text(json.dumps({"job": job}), encoding="utf-8")
    with open(pub / "data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    (work / "timeline.json").write_text(json.dumps(data["timeline"], indent=2), encoding="utf-8")
    print(f"  ✓ data.json ({(pub / 'data.json').stat().st_size / 1e6:.1f} Mo)")

    if args.no_render:
        print("\n(rendu ignoré : --no-render) — prévisualise avec `npm run studio` dans remotion/")
        return out_mp4

    step("Rendu vidéo Remotion 1080×1920 @ %d fps" % fps)
    render(job, out_mp4, cfg, n_frames)
    print(f"\n✅ Terminé en {time.time() - t_all:.0f}s → {out_mp4}")
    return out_mp4


# Mise en page du template 2 (coordonnées 1080×1920)
BREAKER_LAYOUT = {
    "cx": 540, "cy": 900, "innerRadius": 150, "spacing": 12.0, "ringWidth": 2.2,
    "maxRadius": 1150, "ballOffset": 30.0, "ballRadius": 11.0, "ballSpeed": 900.0,
    "advanceSpeed": 430.0,
}


def process_breaker(src, cfg, args, job, work, pub, out_mp4, full, sr, duration, stems, fps, t_all):
    """Template 2 : la balle sort du rond et passe dans les espaces des anneaux (son plein),
    puis rentre dans le rond (son étouffé), le tout calé sur les mesures."""
    b = cfg["breaker"]
    step("Analyse : BPM, temps forts, choix du passage (template 2)")
    sub = dict(cfg, pre_drop_duration=b["pre_drop"], post_drop_min=b["duration"] - b["pre_drop"],
               target_duration=b["duration"])
    tl = analysis.choose_passage(sub, duration, sr, full, stems)
    print(f"  ✓ {tl.tempo:.1f} BPM · passage {tl.start:.2f}s → {tl.end:.2f}s · drop à {tl.drop:.2f}s")
    n_total = int(round(((tl.end - tl.start) + mixing.TAIL) * fps))
    a = int(round(tl.start * sr))
    n_s = int(round(((tl.end - tl.start) + mixing.TAIL) * sr))
    full_seg = mixing._pad(full[:, a:a + n_s], n_s)
    seg = {k: mixing._pad(v[:, a:a + n_s], n_s) for k, v in stems.items()}

    step("Calendrier des sorties de la balle")
    # énergie par piste (sur le son plein) pour décider quand / jusqu'où la balle sort
    pre = features.extract(full_seg, seg, sr, fps, n_total, tl)
    fade_out = tl.end - tl.start
    exits = breaker.schedule(tl, pre["stems"], fps, fade_out)
    for x in exits:
        dur = "→ fin" if x["final"] else f"{x['t_in'] - x['t_out']:.1f}s"
        print(f"  · sortie à {x['t_out']:6.2f}s ({dur})"
              + (" · DROP" if x["drop"] else "") + (" · FINAL" if x["final"] else ""))

    step("Audio : étouffé dans le rond, plein dehors")
    outside = [[x["t_out"], x["t_in"] if x["t_in"] is not None else fade_out + 5] for x in exits]
    out_audio = mixing.build_breaker(full, sr, tl, outside, cfg["muffle_cutoff"])
    sf.write(pub / "audio.wav", out_audio.T, sr, subtype="PCM_16")
    n_frames = int(round(out_audio.shape[1] / sr * fps))

    step("Extraction des données audio-réactives")
    feats = features.extract(out_audio, seg, sr, fps, n_frames, tl)
    level = feats.pop("_level")

    step("Simulation : balle, espaces des anneaux, porte du rond")
    st_ = feats["stems"]
    energy = np.clip(0.45 * np.asarray(st_["drums"]) / 100 + 0.35 * np.asarray(st_["bass"]) / 100
                     + 0.2 * np.asarray(st_["other"]) / 100, 0, 1.4)
    sim = breaker.simulate(exits, BREAKER_LAYOUT, level, energy, fps, n_frames, fade_out, int(cfg["seed"]))
    print(f"  ✓ tunnel de {sim['totalRings']} anneaux · compteur {sim['totalRings']} → 0")

    data = {
        "version": 2, "template": "breaker", "job": job, "title": src.stem,
        "fps": fps, "width": cfg["width"], "height": cfg["height"], "durationInFrames": n_frames,
        "accent": cfg["accent_color"], "beatFx": float(cfg["beat_effects"]),
        "layout": BREAKER_LAYOUT, "ringColors": b["ring_colors"], "ballColor": b["ball_color"],
        "song": songinfo.song_info(src, cfg.get("song_name")) if cfg["show_song_name"] else None,
        "timeline": {"tempo": tl.tempo, "bar": tl.bar, "start": tl.start, "drop": tl.drop,
                     "transitions": tl.transitions,
                     "transitionFrames": [int(round(t * fps)) for t in tl.transitions],
                     "fadeOutFrame": int(round(fade_out * fps))},
        "features": feats, **sim,
    }
    cover_name = None
    if cfg["show_cover"]:
        img, origin = cover.find_cover(src, cfg.get("cover"))
        if img:
            cover.export_cover(img, pub / "cover.png")
            cover_name = "cover.png"
        print(f"  · pochette : {origin}")
    data["cover"] = cover_name
    (REMOTION / "public" / "jobs" / "latest.json").write_text(json.dumps({"job": job}), encoding="utf-8")
    with open(pub / "data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  ✓ data.json ({(pub / 'data.json').stat().st_size / 1e6:.1f} Mo)")
    if args.no_render:
        return out_mp4
    step("Rendu vidéo Remotion (template 2) 1080×1920 @ %d fps" % fps)
    render(job, out_mp4, cfg, n_frames, comp="RingBreaker")
    print(f"\n✅ Terminé en {time.time() - t_all:.0f}s → {out_mp4}")
    return out_mp4


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=Path, help="musiques à traiter (défaut : ./input)")
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    ap.add_argument("--color", help="couleur des effets, ex. #7FD1FF")
    ap.add_argument("--template", choices=["stems", "breaker"],
                    help="stems = décomposition 0/5→5/5 (template 1) · breaker = casse-anneaux (template 2)")
    ap.add_argument("--drop", type=float, help="forcer l'instant du drop (s)")
    ap.add_argument("--duration", type=float, help="durée cible (s)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--pre-drop", type=float, help="durée de la progression 0/5→4/5 (s)")
    ap.add_argument("--cta", help="texte d'appel à l'action au son complet")
    ap.add_argument("--cta-sub", help="sous-texte de l'appel à l'action")
    ap.add_argument("--cta-delay", type=float, help="délai d'apparition du texte après le drop (s)")
    ap.add_argument("--cta-pulse", action="store_true", help="le texte pulse sur le rythme")
    ap.add_argument("--bg-video", help="clip vidéo à afficher en transparence en fond")
    ap.add_argument("--bg-opacity", type=float, help="opacité du clip en fond (défaut 0.32)")
    ap.add_argument("--badge", help='petite étiquette en haut, ex. "SON 1 / 2"')
    ap.add_argument("--post-drop", type=float, help="durée minimale du son complet (s)")
    ap.add_argument("--cover", help="image de pochette à afficher au son complet")
    ap.add_argument("--name", help='nom affiché au son complet, ex. "Jamso - Pilote"')
    ap.add_argument("--all", action="store_true", help="retraiter même si la vidéo existe")
    ap.add_argument("--no-render", action="store_true", help="préparer les données sans rendre")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.color:
        cfg["accent_color"] = args.color
    if args.drop is not None:
        cfg["drop_time"] = args.drop
    if args.duration:
        cfg["target_duration"] = args.duration
        cfg["pre_drop_duration"] = args.duration * 0.65
        cfg["post_drop_min"] = args.duration * 0.3
    if args.template:
        cfg["template"] = args.template
    if args.cover:
        cfg["cover"] = args.cover
    if args.name:
        cfg["song_name"] = args.name
    for k_, v_ in (("cta_text", args.cta), ("cta_subtext", args.cta_sub), ("cta_delay", args.cta_delay),
                   ("badge", args.badge)):
        if v_ is not None:
            cfg[k_] = v_
    if args.bg_video:
        cfg["bg_video"] = args.bg_video
    if args.bg_opacity is not None:
        cfg["bg_opacity"] = args.bg_opacity
    if args.cta_pulse:
        cfg["cta_pulse"] = True
    if args.pre_drop:
        cfg["pre_drop_duration"] = args.pre_drop
    if args.post_drop:
        cfg["post_drop_min"] = args.post_drop
    if args.duration and not (args.pre_drop or args.post_drop):
        pass
    elif args.duration:
        cfg["target_duration"] = args.duration
    if args.seed is not None:
        cfg["seed"] = args.seed

    files = args.files or sorted(p for p in (ROOT / "input").iterdir()
                                 if p.suffix.lower() in AUDIO_EXT)
    if not args.files and not args.all:
        files = [p for p in files if not (ROOT / "output" / f"{slugify(p.stem)}.mp4").exists()]
    if not files:
        print("Aucune nouvelle musique dans input/ (utilise --all pour tout régénérer).")
        return
    print(f"StemViz · {len(files)} musique(s) · {platform.system()} · "
          f"GPU NVIDIA : {'oui' if has_nvidia() else 'non'}")
    failed = []
    for f in files:
        try:
            process(f, cfg, args)
        except Exception as e:  # continue avec les autres fichiers
            import traceback

            traceback.print_exc()
            failed.append((f.name, str(e)))
    if failed:
        print("\n❌ Échecs : " + "; ".join(f"{n} ({e})" for n, e in failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
