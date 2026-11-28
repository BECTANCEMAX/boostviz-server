"""Chargement de la configuration (config.yaml + valeurs par défaut)."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

DEFAULTS = {
    "accent_color": "#E9B8AE",
    "target_duration": 32,
    "pre_drop_duration": 21,
    "post_drop_min": 10,
    "drop_time": None,
    "titles": ["VOIX ÉTOUFFÉE", "VOIX", "+ MÉLODIE", "+ BASSE", "+ BATTERIE", "SON COMPLET"],
    "ring_labels": ["VOIX", "MÉLODIE", "BASSE", "BATTERIE", "DROP"],
    "cta_text": "ABONNE-TOI POUR LE PROCHAIN DROP",
    "cta_subtext": "plusieurs sons par jour",
    "muffle_cutoff": 550,
    "show_song_name": True,
    "show_cover": True,
    "cover": None,
    "cover_shape": "square",
    "ball_color": "auto",
    "song_name": None,
    "beat_effects": 1.0,
    "demucs_model": "htdemucs",
    "device": "auto",
    "fps": 60,
    "width": 1080,
    "height": 1920,
    "video_encoder": "auto",
    "crf": 16,
    "concurrency": None,
    "gl": "auto",
    "seed": 7,
}


def load_config(path: Path | None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
        cfg.update({k: v for k, v in user.items() if v is not None or k in ("drop_time", "song_name", "cover")})
    if len(cfg["titles"]) != 6 or len(cfg["ring_labels"]) != 5:
        raise ValueError("config: 'titles' doit contenir 6 entrées et 'ring_labels' 5 entrées")
    return cfg
