"""Outils communs : client HTTP, limitation de débit, normalisation et score de ressemblance."""
from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher

import httpx

UA = "StemVizLive/1.0 (self-hosted song request overlay)"
VERSION_WORDS = ["remix", "rmx", "live", "acoustic", "acoustique", "instrumental", "instru", "karaoke",
                 "sped up", "speed up", "slowed", "reverb", "8d", "cover", "edit", "extended", "clean",
                 "radio edit", "version", "a cappella", "acapella", "mashup", "bootleg", "nightcore"]


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def strip_feat(s: str) -> str:
    return re.sub(r"\s*[\(\[]?\b(feat|ft|featuring|avec)\b\.?.*$", "", s or "", flags=re.I).strip()


_NOISE = re.compile(r"[\(\[\{][^\)\]\}]*\b(free|download|dl|prod|wav|mp3|out now|type beat|official|clip|lyrics?|visuali[sz]er)\b[^\)\]\}]*[\)\]\}]"
                    r"|\b(free download|free dl|wav free download)\b|-\s*free download\s*-", re.I)


def clean_title(s: str) -> str:
    """Retire le bruit des titres de plateformes (« [FREE DOWNLOAD] », « (Prod. by X) », émojis…)."""
    s = _NOISE.sub(" ", s or "")
    s = re.sub(r"[^\w\s'&-]", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -")


def sim(a: str, b: str) -> float:
    a, b = fold(a), fold(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def token_cover(query: str, text: str) -> float:
    """Part des mots de la requête retrouvés (avec tolérance aux fautes) dans le texte."""
    q = fold(query).split()
    t = fold(text).split()
    if not q or not t:
        return 0.0
    hits = []
    for w in q:
        best = max(SequenceMatcher(None, w, x).ratio() for x in t)
        hits.append(best if best >= 0.75 else 0.0)
    return sum(hits) / len(hits)


def version_tags(text: str) -> set[str]:
    f = " " + fold(text) + " "
    return {w for w in VERSION_WORDS if f" {w} " in f}


@dataclass
class Candidate:
    """Résultat de catalogue (métadonnées uniquement, JAMAIS d'audio)."""
    title: str
    artist: str
    catalog: str
    album: str = ""
    duration: float = 0.0
    isrc: str = ""
    cover: str = ""
    link: str = ""
    popularity: float = 0.0      # 0..1
    release_type: str = ""
    score: float = 0.0
    sources: list = field(default_factory=list)

    def dict(self):
        return asdict(self)


@dataclass
class AudioCandidate:
    """Fichier audio récupérable AVEC autorisation (téléchargement permis par l'artiste / la licence)."""
    provider: str
    id: str
    title: str
    artist: str
    duration: float
    download_url: str
    license: str
    page: str = ""
    cover: str = ""
    ext: str = "mp3"

    def dict(self):
        return asdict(self)


class RateLimiter:
    def __init__(self, per_second: float):
        self.min_dt = 1.0 / per_second
        self.last = 0.0
        self.lock = asyncio.Lock()

    async def wait(self):
        async with self.lock:
            dt = time.monotonic() - self.last
            if dt < self.min_dt:
                await asyncio.sleep(self.min_dt - dt)
            self.last = time.monotonic()


def make_client(transport=None) -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": UA}, timeout=httpx.Timeout(6.0, read=20.0),
                             follow_redirects=True, transport=transport)
