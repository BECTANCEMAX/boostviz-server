"""Catalogues de RECHERCHE (métadonnées : titre, artiste, durée, ISRC, pochette, liens).

Aucun de ces services ne fournit de fichier audio exploitable : les extraits de 30 s (Deezer, iTunes)
sont réservés à la prévisualisation et ne sont PAS utilisés ici.

* Deezer   — api.deezer.com/search, sans clé, quotas ~50 requêtes / 5 s ; « rank » = popularité.
* iTunes   — itunes.apple.com/search, sans clé, ~20 requêtes / min recommandées.
* MusicBrainz — musicbrainz.org/ws/2, sans clé, 1 requête / s max, User-Agent identifiable obligatoire.
"""
from __future__ import annotations

import math

import httpx

from .common import Candidate, RateLimiter, strip_feat

_mb_limit = RateLimiter(1.0)
_itunes_limit = RateLimiter(0.33)


async def deezer(client: httpx.AsyncClient, query: str, base="https://api.deezer.com", limit=10) -> list[Candidate]:
    r = await client.get(f"{base}/search", params={"q": query, "limit": limit})
    r.raise_for_status()
    out = []
    for t in r.json().get("data", []):
        rank = float(t.get("rank") or 0)
        out.append(Candidate(
            title=t.get("title") or "", artist=(t.get("artist") or {}).get("name", ""), catalog="deezer",
            album=(t.get("album") or {}).get("title", ""), duration=float(t.get("duration") or 0),
            cover=(t.get("album") or {}).get("cover_xl") or (t.get("album") or {}).get("cover_big") or "",
            link=t.get("link") or "", popularity=min(1.0, math.log10(rank + 1) / 6.0) if rank else 0.0,
            isrc=t.get("isrc") or "",
        ))
    return out


async def itunes(client: httpx.AsyncClient, query: str, base="https://itunes.apple.com", limit=10,
                 country="FR") -> list[Candidate]:
    await _itunes_limit.wait()
    r = await client.get(f"{base}/search", params={"term": query, "media": "music", "entity": "song",
                                                    "limit": limit, "country": country})
    r.raise_for_status()
    out = []
    for t in r.json().get("results", []):
        art = (t.get("artworkUrl100") or "").replace("100x100", "600x600")
        out.append(Candidate(
            title=t.get("trackName") or "", artist=t.get("artistName") or "", catalog="itunes",
            album=t.get("collectionName") or "", duration=float(t.get("trackTimeMillis") or 0) / 1000,
            cover=art, link=t.get("trackViewUrl") or "",
            release_type="compilation" if "compil" in (t.get("collectionName") or "").lower() else "",
        ))
    return out


async def musicbrainz(client: httpx.AsyncClient, query: str, base="https://musicbrainz.org", limit=10) -> list[Candidate]:
    await _mb_limit.wait()
    r = await client.get(f"{base}/ws/2/recording", params={"query": query, "fmt": "json", "limit": limit})
    r.raise_for_status()
    out = []
    for t in r.json().get("recordings", []):
        credit = " & ".join(a.get("name", "") for a in t.get("artist-credit", []) if isinstance(a, dict))
        rels = t.get("releases") or []
        rtype = ""
        if rels:
            rtype = ((rels[0].get("release-group") or {}).get("primary-type") or "").lower()
        out.append(Candidate(
            title=t.get("title") or "", artist=strip_feat(credit) or credit, catalog="musicbrainz",
            album=rels[0].get("title", "") if rels else "", duration=float(t.get("length") or 0) / 1000,
            isrc=(t.get("isrcs") or [""])[0], popularity=float(t.get("score") or 0) / 400.0,
            link=f"https://musicbrainz.org/recording/{t.get('id')}" if t.get("id") else "", release_type=rtype,
        ))
    return out


CATALOGS = {"deezer": deezer, "itunes": itunes, "musicbrainz": musicbrainz}
