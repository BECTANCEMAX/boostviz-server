"""Résolution d'une demande du chat : texte libre → morceau identifié → audio autorisé → bibliothèque.

1. Surnoms (« nono » → Werenoi…), nettoyage du texte.
2. Recherche simultanée dans les catalogues (Deezer, iTunes, MusicBrainz) → candidats.
3. Choix de la BONNE version : ressemblance titre/artiste, consensus entre catalogues, popularité,
   pénalité remix / live / sped up / instrumental… (sauf si le spectateur les demande).
4. Déjà dans la bibliothèque (même sous un autre nom de fichier) → on joue.
5. Sinon, recherche d'un fichier AUTORISÉ (Audius téléchargeable, Jamendo sous licence) qui correspond
   (titre, artiste, durée ±8 s) → téléchargé dans library/auto/ (+ fiche de provenance .json).
6. Sinon → liste de souhaits, avec le morceau identifié (pochette, liens d'achat).
Les résolutions sont mises en cache (live_cache/resolve_cache.json).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from . import catalogs, sources
from .common import (AudioCandidate, Candidate, clean_title, fold, make_client, sim, strip_feat, token_cover,
                     version_tags)

log = logging.getLogger("live.online")


@dataclass
class Resolution:
    query: str
    status: str                        # local | fetched | wishlist | unknown | error
    identified: dict | None = None
    track_id: str | None = None
    audio: dict | None = None
    alternatives: list = field(default_factory=list)
    message: str = ""
    elapsed: float = 0.0


def score_candidate(c: Candidate, query: str) -> float:
    full = f"{c.title} {c.artist}"
    cover = token_cover(query, full)
    # tout le titre doit être présent dans la requête (sinon « Jalouse » ≠ « Jalouse remix party »)
    title_in = token_cover(strip_feat(c.title), query)
    s = 0.45 * cover + 0.25 * title_in + 0.15 * max(sim(query, full), sim(query, c.title)) + 0.15 * c.popularity
    wanted = version_tags(query)
    extra = version_tags(f"{c.title} {c.album}") - wanted
    s -= 0.25 * len(extra)                      # mauvaise version (remix, live, sped up…)
    if c.release_type in ("compilation", "live"):
        s -= 0.05
    if c.duration and not (60 <= c.duration <= 480):
        s -= 0.1
    return round(s, 4)


def cluster_key(c: Candidate) -> tuple:
    return fold(strip_feat(c.title))[:40], fold(c.artist.split("&")[0].split(",")[0])[:25]


def pick_best(cands: list[Candidate], query: str) -> tuple[Candidate | None, list[Candidate]]:
    if not cands:
        return None, []
    for c in cands:
        c.score = score_candidate(c, query)
    groups: dict[tuple, list[Candidate]] = {}
    for c in cands:
        groups.setdefault(cluster_key(c), []).append(c)
    merged = []
    for g in groups.values():
        g.sort(key=lambda c: -c.score)
        best = Candidate(**{**g[0].dict()})
        cats = sorted({c.catalog for c in g})
        best.sources = cats
        best.score = round(g[0].score + 0.06 * (len(cats) - 1), 4)   # consensus entre catalogues
        for c in g:                                                     # complète les infos manquantes
            best.isrc = best.isrc or c.isrc
            best.cover = best.cover or c.cover
            best.duration = best.duration or c.duration
        best.link = next((c.link for c in g if c.catalog == "deezer"), best.link)
        merged.append(best)
    merged.sort(key=lambda c: -c.score)
    return merged[0], merged[1:5]


def match_audio(a: AudioCandidate, ident: Candidate | None, query: str) -> float:
    if ident:
        t = clean_title(strip_feat(a.title))
        s = 0.55 * max(sim(t, strip_feat(ident.title)), token_cover(strip_feat(ident.title), t) * 0.95) \
            + 0.35 * sim(a.artist, ident.artist)
        if ident.duration and a.duration:
            s += 0.1 if abs(ident.duration - a.duration) <= 8 else -0.3
        return s
    return token_cover(query, f"{a.title} {a.artist}")


class Resolver:
    def __init__(self, cfg_get, library, lib_dir: Path, cache_path: Path, transport=None):
        self.get = cfg_get
        self.library = library
        self.lib_dir = lib_dir
        self.cache_path = cache_path
        self.transport = transport
        self.cache: dict = {}
        if cache_path.exists():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                self.cache = {}
        self.inflight: dict[str, asyncio.Future] = {}
        self.stats = {"searches": 0, "fetched": 0, "wishlist": 0, "errors": 0}

    def _o(self, *k, default=None):
        v = self.get("online", *k)
        return default if v is None else v

    def expand_aliases(self, query: str) -> str:
        q = " " + query + " "
        for nick, real in (self._o("aliases", default={}) or {}).items():
            q = re.sub(rf"(?i)(?<!\w){re.escape(nick)}(?!\w)", real, q)
        return q.strip()

    def _save(self):
        try:
            self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    async def resolve(self, query: str) -> Resolution:
        key = fold(query)
        hit = self.cache.get(key)
        ttl = 7 * 86400 if (hit or {}).get("status") in ("wishlist", "unknown") else 10 ** 10
        if hit and time.time() - hit.get("t", 0) < ttl:
            r = Resolution(**hit["res"])
            if r.status in ("local", "fetched") and r.track_id and self.library.get(r.track_id):
                return r
            if r.status in ("wishlist", "unknown"):
                return r
        if key in self.inflight:               # même demande en cours : on attend son résultat
            return await asyncio.shield(self.inflight[key])
        fut = asyncio.get_running_loop().create_future()
        self.inflight[key] = fut
        try:
            res = await self._resolve(query)
            if res.status != "error":
                self.cache[key] = {"t": time.time(), "res": res.__dict__}
                self._save()
            fut.set_result(res)
            return res
        except Exception as e:
            self.stats["errors"] += 1
            res = Resolution(query, "error", message=f"{type(e).__name__}: {e}")
            fut.set_result(res)
            return res
        finally:
            self.inflight.pop(key, None)

    async def _resolve(self, raw: str) -> Resolution:
        t0 = time.time()
        self.stats["searches"] += 1
        query = self.expand_aliases(raw)
        async with make_client(self.transport) as client:
            # 2) catalogues en parallèle (chaque échec est isolé)
            enabled = self._o("catalogs", default=["deezer", "itunes", "musicbrainz"])
            bases = self._o("endpoints", default={}) or {}
            tasks = []
            for name in enabled:
                fn = catalogs.CATALOGS.get(name)
                if fn:
                    kw = {"base": bases[name]} if name in bases else {}
                    tasks.append(asyncio.wait_for(fn(client, query, **kw), timeout=8))
            results = await asyncio.gather(*tasks, return_exceptions=True)
            cands = []
            for name, r in zip(enabled, results):
                if isinstance(r, Exception):
                    log.warning("catalogue %s indisponible : %s", name, r)
                else:
                    cands += r
            if results and all(isinstance(r, Exception) for r in results):
                # tous les catalogues injoignables : erreur temporaire, surtout pas mise en cache
                return Resolution(raw, "error", message="catalogues injoignables", elapsed=round(time.time() - t0, 2))
            best, alts = pick_best(cands, query)
            if best and best.score < float(self._o("min_confidence", default=0.55)):
                alts = [best] + alts
                best = None
            ident = best.dict() if best else None
            # 4) déjà en bibliothèque sous un autre nom ?
            probe = f"{best.title} {best.artist}" if best else query
            local = self.library.match(probe, threshold=0.72 if best else 0.6)
            if local:
                return Resolution(raw, "local", ident, local["id"], message=f"{local['title']} ({local['artist']})",
                                  elapsed=round(time.time() - t0, 2))
            # 5) sources audio autorisées
            src_q = f"{strip_feat(best.title)} {best.artist}" if best else query
            audio, via_ident = await self._find_audio(client, src_q, best, query, bases)
            if audio:
                # si le fichier correspond à la demande brute mais pas au morceau identifié (artiste
                # indépendant homonyme d'un titre connu), on garde les infos de la source audio
                path = await self._download(client, audio, best if via_ident else None)
                if path:
                    await asyncio.to_thread(self.library.scan)
                    tid = next((t["id"] for t in self.library.tracks.values() if t["path"] == str(path)), None)
                    if tid:
                        self.stats["fetched"] += 1
                        return Resolution(raw, "fetched", ident, tid, audio.dict(),
                                          message=f"{audio.title} ({audio.artist}) via {audio.provider}",
                                          elapsed=round(time.time() - t0, 2))
        status = "wishlist" if best else "unknown"
        self.stats["wishlist"] += 1
        msg = (f"{best.title} ({best.artist}) identifié — pas de source audio autorisée" if best
               else "aucun morceau correspondant dans les catalogues")
        return Resolution(raw, status, ident, alternatives=[a.dict() for a in alts[:3]], message=msg,
                          elapsed=round(time.time() - t0, 2))

    async def _find_audio(self, client, q, ident, raw, bases) -> tuple[AudioCandidate | None, bool]:
        srcs = self._o("sources", default={}) or {}
        tasks, names = [], []
        if (srcs.get("audius") or {}).get("enabled", True):
            kw = {"base": bases["audius"]} if "audius" in bases else {}
            for qq in dict.fromkeys([q, raw]):        # requête identifiée + requête brute du spectateur
                tasks.append(asyncio.wait_for(sources.audius(client, qq, require_downloadable=True, **kw), timeout=10))
                names.append("audius")
        jam = srcs.get("jamendo") or {}
        if jam.get("enabled") and jam.get("client_id"):
            kw = {"base": bases["jamendo"]} if "jamendo" in bases else {}
            tasks.append(asyncio.wait_for(sources.jamendo(client, q, jam["client_id"],
                                                          commercial=not jam.get("non_commercial_only", False), **kw),
                                          timeout=10))
            names.append("jamendo")
        found = []
        for name, r in zip(names, await asyncio.gather(*tasks, return_exceptions=True)):
            if isinstance(r, Exception):
                log.warning("source %s indisponible : %s", name, r)
            else:
                found += r
        best, best_s, via_ident = None, 0.0, True
        seen = set()
        for a in found:
            if (a.provider, a.id) in seen:
                continue
            seen.add((a.provider, a.id))
            s_id = match_audio(a, ident, raw) if ident else 0.0
            # demande brute : seulement si le spectateur a nommé l'artiste de ce fichier (sinon un homonyme
            # inconnu pourrait remplacer le titre célèbre demandé)
            title = clean_title(strip_feat(a.title))
            if token_cover(a.artist, raw) >= 0.8:
                s_raw = 0.7 * token_cover(raw, f"{title} {a.artist}") + 0.3 * token_cover(title, raw)
            else:
                s_raw = 0.0
            s, v = (s_id, True) if s_id >= s_raw else (s_raw, False)
            if s > best_s:
                best, best_s, via_ident = a, s, v
        if best and best_s >= 0.75:
            return best, via_ident
        return None, True

    async def _download(self, client: httpx.AsyncClient, a: AudioCandidate, ident: Candidate | None) -> Path | None:
        artist = (ident.artist if ident else a.artist) or a.artist
        title = (ident.title if ident else a.title) or a.title
        safe = re.sub(r'[\\/:*?"<>|]+', " ", f"{artist} - {title}").strip()[:120]
        auto = self.lib_dir / "auto"
        auto.mkdir(parents=True, exist_ok=True)
        dst = auto / f"{safe}.{a.ext}"
        tmp = dst.with_suffix(".part")
        max_mb = float(self._o("max_download_mb", default=40))
        async with client.stream("GET", a.download_url) as r:
            r.raise_for_status()
            size = 0
            with open(tmp, "wb") as f:
                async for chunk in r.aiter_bytes(1 << 16):
                    size += len(chunk)
                    if size > max_mb * 1e6:
                        raise RuntimeError("fichier trop volumineux")
                    f.write(chunk)
        tmp.rename(dst)
        prov = {"provider": a.provider, "id": a.id, "license": a.license, "page": a.page,
                "fetched_at": time.time(), "identified": ident.dict() if ident else None, "source_title": a.title,
                "source_artist": a.artist}
        dst.with_suffix(".json").write_text(json.dumps(prov, ensure_ascii=False, indent=1), encoding="utf-8")
        if a.cover and not dst.with_suffix(".jpg").exists():
            try:
                rc = await client.get(a.cover)
                if rc.status_code == 200:
                    dst.with_suffix(".jpg").write_bytes(rc.content)
            except Exception:
                pass
        log.info("téléchargé (%s) : %s", a.provider, dst.name)
        return dst
