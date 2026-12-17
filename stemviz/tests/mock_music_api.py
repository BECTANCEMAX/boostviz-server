"""Faux services musicaux (formats de réponse réels de Deezer / iTunes / MusicBrainz / Audius) pour
tester la recherche en ligne sans Internet. Utilisé par tests/test_online.py et le test d'intégration
(`python tests/mock_music_api.py` → http://127.0.0.1:8799)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from live.online.common import fold  # noqa: E402

try:  # serveur HTTP de test (annotations résolues au niveau du module pour FastAPI)
    from fastapi import FastAPI, Request
    from fastapi.responses import Response
except ImportError:  # pragma: no cover
    FastAPI = Request = Response = None

AUDIO = ROOT / "input" / "Capella.mp3"   # fichier de démonstration servi comme « morceau indé »

DEEZER = [
    {"id": 1, "title": "Criminel", "rank": 812000, "duration": 176, "link": "https://www.deezer.com/track/1",
     "artist": {"name": "Mouska"}, "album": {"title": "Criminel", "cover_xl": ""}},
    {"id": 2, "title": "Criminel (Sped Up)", "rank": 230000, "duration": 141, "link": "https://www.deezer.com/track/2",
     "artist": {"name": "Mouska"}, "album": {"title": "Criminel (Sped Up)", "cover_xl": ""}},
    {"id": 3, "title": "Criminel (Remix)", "rank": 90000, "duration": 190, "link": "https://www.deezer.com/track/3",
     "artist": {"name": "DJ Random"}, "album": {"title": "Remixes", "cover_xl": ""}},
    {"id": 4, "title": "Solaire", "rank": 15000, "duration": 160, "link": "https://www.deezer.com/track/4",
     "artist": {"name": "Kael"}, "album": {"title": "Solaire", "cover_xl": ""}},
    {"id": 5, "title": "Pyramide", "rank": 900000, "duration": 206, "link": "https://www.deezer.com/track/5",
     "artist": {"name": "Werenoi"}, "album": {"title": "Diamant noir", "cover_xl": ""}},
]
ITUNES = [
    {"trackName": "Criminel", "artistName": "Mouska", "collectionName": "Criminel - Single", "trackTimeMillis": 176500,
     "artworkUrl100": "", "trackViewUrl": "https://music.apple.com/fr/album/criminel/1"},
]
MB = [
    {"id": "mb-1", "title": "Criminel", "length": 176000, "score": 100, "isrcs": ["FRX202400001"],
     "artist-credit": [{"name": "Mouska"}], "releases": [{"title": "Criminel", "release-group": {"primary-type": "Single"}}]},
]
AUDIUS = [
    {"id": "a1", "title": "Minuit Bleu", "duration": 178, "permalink": "/novalune/minuit-bleu",
     "user": {"name": "Nova Lune", "handle": "novalune"}, "is_downloadable": True, "artwork": {}},
    {"id": "a2", "title": "Solaire", "duration": 160, "permalink": "/kael/solaire",
     "user": {"name": "Kael", "handle": "kael"}, "is_downloadable": False, "artwork": {}},
]


def _hit(q: str, text: str) -> bool:
    qs = set(fold(q).split())
    return bool(qs & set(fold(text).split()))


def search(items, q, fields):
    return [i for i in items if _hit(q, " ".join(str(f(i)) for f in fields))]


def handler(request):
    """httpx.MockTransport"""
    import httpx

    p, q = request.url.path, request.url.params
    if p.endswith("/deezer/search") or (request.url.host == "api.deezer.com" and p == "/search"):
        return httpx.Response(200, json={"data": search(DEEZER, q["q"], [lambda i: i["title"], lambda i: i["artist"]["name"]])})
    if p.endswith("/itunes/search") or request.url.host == "itunes.apple.com":
        return httpx.Response(200, json={"results": search(ITUNES, q["term"], [lambda i: i["trackName"], lambda i: i["artistName"]])})
    if p.endswith("/ws/2/recording"):
        return httpx.Response(200, json={"recordings": search(MB, q["query"], [lambda i: i["title"], lambda i: i["artist-credit"][0]["name"]])})
    if p.rstrip("/").endswith("/audius") or (request.url.host == "api.audius.co" and p in ("", "/")):
        base = str(request.url).split("?")[0].rstrip("/")
        return httpx.Response(200, json={"data": [base + "/node"]})
    if p.endswith("/v1/tracks/search"):
        return httpx.Response(200, json={"data": search(AUDIUS, q["query"], [lambda i: i["title"], lambda i: i["user"]["name"]])})
    if "/v1/tracks/" in p and p.endswith("/download"):
        return httpx.Response(200, content=AUDIO.read_bytes(), headers={"content-type": "audio/mpeg"})
    return httpx.Response(404, json={"error": p})


def serve(port=8799):
    """Même chose en vrai serveur HTTP (pour le test d'intégration du live)."""
    import httpx
    import uvicorn

    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET"])
    async def any_(path: str, request: Request):
        r = handler(httpx.Request("GET", str(request.url)))
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    serve()
