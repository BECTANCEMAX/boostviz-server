"""Configuration du mode LIVE (live.yaml + réglages modifiés depuis l'admin, persistés)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml

LIVE_DIR = Path(__file__).resolve().parent
ROOT = LIVE_DIR.parent  # dossier stemviz/


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class LiveConfig:
    def __init__(self, path: Path | None = None):
        self.path = path or LIVE_DIR / "live.yaml"
        with open(self.path, encoding="utf-8") as f:
            self.base = yaml.safe_load(f) or {}
        self.cache_dir = (ROOT / self.base.get("cache_dir", "live_cache")).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.overrides_path = self.cache_dir / "settings.json"
        self.overrides = {}
        if self.overrides_path.exists():
            try:
                self.overrides = json.loads(self.overrides_path.read_text(encoding="utf-8"))
            except Exception:
                self.overrides = {}

    @property
    def data(self) -> dict:
        return _merge(self.base, self.overrides)

    def get(self, *keys, default=None):
        d = self.data
        for k in keys:
            if not isinstance(d, dict) or k not in d:
                return default
            d = d[k]
        return d

    def update(self, patch: dict) -> dict:
        self.overrides = _merge(self.overrides, patch)
        self.overrides_path.write_text(json.dumps(self.overrides, indent=2, ensure_ascii=False), encoding="utf-8")
        return self.data

    def library_dirs(self) -> list[Path]:
        return [(ROOT / d).resolve() for d in self.get("library_dirs", default=["library"])]
