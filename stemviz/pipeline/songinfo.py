"""Nom du morceau (artiste / titre) : tags, puis nom de fichier, nettoyés."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

_JUNK = re.compile(
    r"\s*[\(\[\{][^\)\]\}]*(clip|officiel|official|video|vidéo|audio|lyrics?|paroles|visuali[sz]er|"
    r"prod|hd|4k|remaster|explicit|freestyle video)[^\)\]\}]*[\)\]\}]"
    r"|\s*[-–|]\s*(clip officiel|official (music )?video|visuali[sz]er|audio officiel|lyrics?)\s*$"
    r"|\s+(clip officiel|official video|visuali[sz]er)\s*$",
    re.I,
)


def _clean(s: str) -> str:
    s = s.replace("_", " ")
    s = re.sub(r"\s*\[[^\]]*\]", "", s)   # « [Grand Garçon] » (album) → retiré
    s = re.sub(r"(?:^|\s)#[^\W\d]\w*", "", s)                     # hashtags (#viral), pas « REFR#8 »
    s = re.sub(r"\s*\(?\b(disponible|dispo|out now|sortie)\b.*$", "", s, flags=re.I)  # « Disponible Vendredi »
    for _ in range(3):
        s = _JUNK.sub("", s)
    return re.sub(r"\s{2,}", " ", s).strip(" -–|")


def _split(s: str):
    s = _clean(s)
    m = re.split(r"\s+[-–—]\s+|\s*[-–—]\s+|\s+[-–—]\s*", s, maxsplit=1)
    return (m[0].strip(), _clean(m[1])) if len(m) == 2 and m[0] and m[1] else (None, s)


def song_info(path: Path, override: str | None = None) -> dict:
    if override:
        a, t = _split(override)
        return {"artist": a or "", "title": t}
    tags = {}
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
                             capture_output=True, text=True).stdout
        tags = {k.lower(): v for k, v in json.loads(out).get("format", {}).get("tags", {}).items()}
    except Exception:
        pass
    # « Artiste - Titre » dans le tag titre ou le nom de fichier = le plus fiable
    # (le tag artiste est souvent le nom de la chaîne YouTube)
    for cand in (tags.get("title", ""), path.stem):
        a, t = _split(cand)
        if a:
            return {"artist": a, "title": t}
    title = _clean(tags.get("title") or path.stem)
    artist = re.sub(r"\s*-\s*topic\s*$", "", tags.get("artist", ""), flags=re.I)  # chaînes YouTube « Topic »
    return {"artist": _clean(artist), "title": title}


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(song_info(Path(p)))
