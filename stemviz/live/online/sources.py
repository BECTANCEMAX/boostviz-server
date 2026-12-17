"""Sources AUDIO autorisées — uniquement des fichiers dont le téléchargement est permis.

* Audius  — API publique, gratuite ; on ne prend que les morceaux que l'artiste a rendus
            TÉLÉCHARGEABLES (is_downloadable / download.is_downloadable). Usage encadré par les
            « API Terms » et l'« Open Music License » d'Audius : crédit de l'artiste obligatoire.
* Jamendo — catalogue Creative Commons ; `audiodownload_allowed` doit être vrai. L'API n'est gratuite
            que pour un usage NON commercial : un live monétisé nécessite une licence Jamendo
            (licensing@jamendo.com). Désactivé par défaut.

Exclus volontairement : YouTube, Spotify, Deezer, Apple Music, SoundCloud (sauf téléchargement
activé par l'artiste et application enregistrée), sites de conversion « YouTube → MP3 ».
"""
from __future__ import annotations

import httpx

from .common import AudioCandidate

_audius_host: dict = {}


async def audius_host(client: httpx.AsyncClient, base="https://api.audius.co") -> str:
    if base not in _audius_host:
        r = await client.get(base)
        r.raise_for_status()
        hosts = r.json().get("data") or []
        _audius_host[base] = hosts[0] if hosts else base
    return _audius_host[base]


def _audius_downloadable(t: dict) -> bool:
    # Téléchargement conditionné (suivre l'artiste, achat USDC…) : pas une autorisation libre.
    if t.get("is_download_gated") or t.get("download_conditions"):
        return False
    if t.get("is_downloadable") is True:
        return True
    dl = t.get("download") or {}
    return bool(dl.get("is_downloadable"))


async def audius(client: httpx.AsyncClient, query: str, base="https://api.audius.co", app="StemVizLive",
                 limit=10, require_downloadable=True) -> list[AudioCandidate]:
    host = await audius_host(client, base)
    r = await client.get(f"{host}/v1/tracks/search", params={"query": query, "app_name": app, "limit": limit})
    r.raise_for_status()
    out = []
    for t in r.json().get("data", []):
        if require_downloadable and not _audius_downloadable(t):
            continue
        tid = str(t.get("id"))
        user = t.get("user") or {}
        out.append(AudioCandidate(
            provider="audius", id=tid, title=t.get("title") or "", artist=user.get("name") or user.get("handle") or "",
            duration=float(t.get("duration") or 0),
            download_url=f"{host}/v1/tracks/{tid}/download?app_name={app}",
            license="Audius (téléchargement autorisé par l'artiste) — créditer l'artiste",
            page=f"https://audius.co{t.get('permalink')}" if t.get("permalink") else "",
            cover=(t.get("artwork") or {}).get("480x480", ""),
        ))
    return out


COMMERCIAL_OK = ("by/", "by-sa/")   # CC BY et CC BY-SA autorisent l'usage commercial


async def jamendo(client: httpx.AsyncClient, query: str, client_id: str, base="https://api.jamendo.com",
                  limit=10, commercial=True) -> list[AudioCandidate]:
    if not client_id:
        return []
    r = await client.get(f"{base}/v3.0/tracks/", params={"client_id": client_id, "format": "json", "search": query,
                                                        "limit": limit, "audiodlformat": "mp32"})
    r.raise_for_status()
    out = []
    for t in r.json().get("results", []):
        if not t.get("audiodownload_allowed") or not t.get("audiodownload"):
            continue
        lic = t.get("license_ccurl") or ""
        if commercial and not any(x in lic for x in COMMERCIAL_OK):
            continue
        out.append(AudioCandidate(
            provider="jamendo", id=str(t.get("id")), title=t.get("name") or "", artist=t.get("artist_name") or "",
            duration=float(t.get("duration") or 0), download_url=t["audiodownload"], license=lic,
            page=t.get("shareurl") or "", cover=t.get("image") or "",
        ))
    return out
