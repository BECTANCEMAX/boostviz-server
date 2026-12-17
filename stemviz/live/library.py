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

INDEX_V = 3  # à incrémenter si l'extraction artiste / titre change
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm"}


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
    def signature(self) -> tuple:
        """Empreinte légère des dossiers (noms + dates) : sert à détecter les nouveaux fichiers."""
        sig = []
        for d in self.cfg.library_dirs() + [ROOT / "clips"]:
            if d.exists():
                sig += [(p.name, p.stat().st_mtime) for p in d.iterdir() if not p.name.startswith(".")]
        return tuple(sorted(sig))

    def scan(self) -> int:
        """Indexe les sons autorisés. Un clip (mp4, mov…) est associé au son du même nom
        (« Clip officiel », « Visualizer »… ignorés) ; un clip seul fournit aussi l'audio."""
        audio_files, videos = [], {}
        for d in self.cfg.library_dirs() + [ROOT / "clips"]:
            if not d.exists():
                continue
            for p in sorted(d.iterdir()):
                if p.name.startswith(".") or not p.is_file():
                    continue
                ext = p.suffix.lower()
                if ext in VIDEO_EXT:
                    videos.setdefault(norm(p.stem), p)
                elif ext in AUDIO_EXT and d != ROOT / "clips":
                    audio_files.append(p)
        found = {}
        used_videos = set()
        sources = [(p, videos.get(norm(p.stem))) for p in audio_files]
        for key, v in videos.items():
            if key not in {norm(p.stem) for p in audio_files}:
                sources.append((None, v))        # clip seul : l'audio est extrait du clip
        for p, clip in sources:
            if p is None:
                p = self._extract_audio(clip)
                if p is None:
                    continue
                name_src = clip
            else:
                name_src = p
            tid = slugify(name_src.stem)
            if tid in found:
                continue
            st = p.stat()
            old = self.tracks.get(tid)
            clip_s = str(clip) if clip else None
            if (old and old.get("path") == str(p) and old.get("mtime") == st.st_mtime
                    and old.get("v") == INDEX_V and old.get("clip") == clip_s):
                found[tid] = old
                continue
            info = songinfo.song_info(name_src)
            found[tid] = {
                "id": tid, "path": str(p), "mtime": st.st_mtime, "file": name_src.name,
                "artist": info.get("artist") or "", "title": info.get("title") or name_src.stem,
                "duration": round(_duration(p), 2), "enabled": (old or {}).get("enabled", True),
                "clip": clip_s, "v": INDEX_V,
            }
            if clip:
                used_videos.add(clip)
        with self.lock:
            self.tracks = found
            self._save()
        return len(found)

    def _extract_audio(self, video: Path) -> Path | None:
        out = self.cfg.cache_dir / "extracted" / (slugify(video.stem) + ".m4a")
        if out.exists() and out.stat().st_mtime >= video.stat().st_mtime:
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-c:a", "copy", str(out)],
                           check=True, timeout=120)
            return out
        except Exception:
            try:  # piste audio non copiable telle quelle → réencodage
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-c:a", "aac", "-b:a", "256k",
                                str(out)], check=True, timeout=300)
                return out
            except Exception:
                return None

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
