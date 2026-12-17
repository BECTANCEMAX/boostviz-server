"""Recherche en ligne (sans Internet, API simulées) : identification de la bonne version, surnoms,
audio autorisé uniquement, liste de souhaits."""
import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import mock_music_api as M  # noqa: E402
from live.online.resolver import Resolver  # noqa: E402

CFG = {"online": {"enabled": True, "catalogs": ["deezer", "itunes", "musicbrainz"], "min_confidence": 0.55,
                  "aliases": {"nono": "Werenoi"}, "sources": {"audius": {"enabled": True}}, "max_download_mb": 40}}


def get(*k):
    d = CFG
    for x in k:
        d = d.get(x) if isinstance(d, dict) else None
    return d


class Lib:
    """Bibliothèque minimale : indexe library/auto à chaque scan."""
    def __init__(self, d: Path):
        self.d = d
        self.tracks = {"werenoi-pyramide": {"id": "werenoi-pyramide", "title": "Pyramide", "artist": "Werenoi",
                                            "file": "Werenoi ft. Damso - Pyramide.mp3", "path": "/x/p.mp3", "enabled": True}}

    def scan(self):
        for p in (self.d / "auto").glob("*.mp3"):
            artist, title = p.stem.split(" - ", 1)
            tid = "auto-" + title.lower().replace(" ", "-")
            self.tracks[tid] = {"id": tid, "title": title, "artist": artist, "file": p.name, "path": str(p), "enabled": True}

    def get(self, i):
        return self.tracks.get(i)

    def match(self, q, threshold=0.55):
        from live.library import Library

        return Library.match(self, q, threshold)

    def search(self, q, limit=5):
        from live.library import Library

        return Library.search(self, q, limit)


def make():
    d = Path(tempfile.mkdtemp())
    lib = Lib(d)
    return Resolver(get, lib, d, d / "cache.json", transport=httpx.MockTransport(M.handler)), lib, d


def run(c):
    return asyncio.run(c)


def test_mainstream_identified_right_version_no_audio():
    r, lib, d = make()
    res = run(r.resolve("criminel mouska"))
    assert res.status == "wishlist", res
    assert res.identified["title"] == "Criminel" and res.identified["artist"] == "Mouska"     # pas « Sped Up »/remix
    assert set(res.identified["sources"]) == {"deezer", "itunes", "musicbrainz"}            # consensus
    assert res.identified["isrc"] == "FRX202400001"
    assert not (d / "auto").exists() or not list((d / "auto").glob("*.mp3"))                # rien téléchargé
    shutil.rmtree(d)


def test_explicit_version_request():
    r, lib, d = make()
    res = run(r.resolve("criminel sped up mouska"))
    assert res.identified["title"] == "Criminel (Sped Up)"
    shutil.rmtree(d)


def test_alias_and_local_library():
    r, lib, d = make()
    res = run(r.resolve("pyramide nono"))          # surnom → Werenoi, déjà en bibliothèque
    assert res.status == "local" and res.track_id == "werenoi-pyramide"
    shutil.rmtree(d)


def test_indie_downloadable_fetched_with_provenance():
    r, lib, d = make()
    res = run(r.resolve("minuit bleu nova lune"))
    assert res.status == "fetched" and res.audio["provider"] == "audius", res
    f = d / "auto" / "Nova Lune - Minuit Bleu.mp3"
    assert f.exists() and f.stat().st_size > 100_000
    assert '"provider": "audius"' in f.with_suffix(".json").read_text()
    assert res.track_id in lib.tracks
    # 2e demande : servie par le cache, sans nouveau téléchargement
    n = r.stats["searches"]
    res2 = run(r.resolve("minuit bleu nova lune"))
    assert res2.status == "fetched" and r.stats["searches"] == n
    shutil.rmtree(d)


def test_not_downloadable_is_never_fetched():
    r, lib, d = make()
    res = run(r.resolve("solaire kael"))            # présent sur Audius mais téléchargement désactivé
    assert res.status == "wishlist" and res.identified["artist"] == "Kael"
    assert not list((d / "auto").glob("*.mp3")) if (d / "auto").exists() else True
    shutil.rmtree(d)


def test_unknown():
    r, lib, d = make()
    res = run(r.resolve("zzz qqq inexistant"))
    assert res.status == "unknown"
    shutil.rmtree(d)


def test_concurrent_same_request_single_search():
    r, lib, d = make()

    async def go():
        return await asyncio.gather(*[r.resolve("criminel mouska") for _ in range(5)])
    res = run(go())
    assert all(x.status == "wishlist" for x in res) and r.stats["searches"] == 1
    shutil.rmtree(d)


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"OK ({n} tests)")
