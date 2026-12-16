"""Bibliothèque de morceaux autorisés : indexation, recherche tolérante (titre / artiste), paroles .lrc."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from .config import ROOT, LiveConfig

sys.path.insert(0, str(ROOT))
from pipeline import songinfo  # noqa: E402

INDEX_V = 2  # à incrémenter si l'extraction artiste / titre change
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"}


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()[:60] or "track"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(feat|ft|clip|officiel|official|video|audio|lyrics?|visuali[sz]er|remix)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _duration(path: Path) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(path)], capture_output=True, text=True, timeout=20).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


class Library:
    def __init__(self, cfg: LiveConfig):
        self.cfg = cfg
        self.index_path = cfg.cache_dir / "library.json"
        self.tracks: dict[str, dict] = {}
        self.lock = threading.Lock()
        if self.index_path.exists():
            try:
                self.tracks = json.loads(self.index_path.read_text(encoding="utf-8"))
            except Exception:
                self.tracks = {}

    # ── indexation
    def scan(self) -> int:
        found = {}
        for d in self.cfg.library_dirs():
            if not d.exists():
                continue
            for p in sorted(d.iterdir()):
                if p.suffix.lower() not in AUDIO_EXT or p.name.startswith("."):
                    continue
                tid = slugify(p.stem)
                st = p.stat()
                old = self.tracks.get(tid)
                if old and old.get("path") == str(p) and old.get("mtime") == st.st_mtime and old.get("v") == INDEX_V:
                    found[tid] = old
                    continue
                info = songinfo.song_info(p)
                found[tid] = {
                    "id": tid, "path": str(p), "mtime": st.st_mtime, "file": p.name,
                    "artist": info.get("artist") or "", "title": info.get("title") or p.stem,
                    "duration": round(_duration(p), 2), "enabled": (old or {}).get("enabled", True), "v": INDEX_V,
                }
        with self.lock:
            self.tracks = found
            self._save()
        return len(found)

    def _save(self):
        self.index_path.write_text(json.dumps(self.tracks, indent=1, ensure_ascii=False), encoding="utf-8")

    def set_enabled(self, tid: str, enabled: bool):
        with self.lock:
            if tid in self.tracks:
                self.tracks[tid]["enabled"] = enabled
                self._save()

    def get(self, tid: str) -> dict | None:
        return self.tracks.get(tid)

    def all(self) -> list[dict]:
        return sorted(self.tracks.values(), key=lambda t: (t["artist"].lower(), t["title"].lower()))

    def lyrics_path(self, tid: str) -> Path | None:
        t = self.get(tid)
        if not t:
            return None
        p = Path(t["path"]).with_suffix(".lrc")
        return p if p.exists() else None

    # ── recherche « !son titre artiste »
    def search(self, query: str, limit: int = 5) -> list[tuple[float, dict]]:
        q = norm(query)
        if not q:
            return []
        q_tokens = set(q.split())
        scored = []
        for t in self.tracks.values():
            if not t.get("enabled", True):
                continue
            title, artist = norm(t["title"]), norm(t["artist"])
            cands = [f"{title} {artist}", f"{artist} {title}", title, norm(Path(t["file"]).stem)]
            ratio = max(SequenceMatcher(None, q, c).ratio() for c in cands if c)
            t_tokens = set(f"{title} {artist}".split())
            # chaque mot demandé : meilleure ressemblance avec un mot du morceau (tolère les fautes)
            hits = []
            for qt in q_tokens:
                best = max((SequenceMatcher(None, qt, tt).ratio() for tt in t_tokens), default=0)
                hits.append(best if best >= 0.75 else 0.0)
            cover = sum(hits) / max(len(hits), 1)
            title_hit = 1.0 if title and (title in q or q in title) else 0.0
            score = 0.45 * ratio + 0.35 * cover + 0.2 * title_hit
            scored.append((round(score, 3), t))
        scored.sort(key=lambda x: -x[0])
        return scored[:limit]

    def match(self, query: str, threshold: float = 0.55) -> dict | None:
        res = self.search(query, 2)
        if not res or res[0][0] < threshold:
            return None
        return res[0][1]


def parse_lrc(path: Path) -> list[list]:
    """[[temps_s, texte], …] trié."""
    lines = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        text = re.sub(r"\[[^\]]*\]", "", raw).strip()
        for m, s in stamps:
            lines.append([int(m) * 60 + float(s), text])
    return sorted(lines, key=lambda x: x[0])
