"""Serveur du mode LIVE : orchestre bibliothèque, préparation, file, chat, overlay et admin.

  overlay  : http://127.0.0.1:8765/overlay   (source navigateur OBS 1080×1920)
  admin    : http://127.0.0.1:8765/admin     (invisible pour les spectateurs)
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import shutil
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import sysstats
from .config import LIVE_DIR, ROOT, LiveConfig
from .library import Library
from .logic import HELP_TEXT, LiveLogic, QueueItem
from .prep import Preparer, package_dir, package_key, package_ready
from .online.resolver import Resolver
from .tikfinity import TikFinityClient

WEB = LIVE_DIR / "web"


class ErrorLog(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.items: deque = deque(maxlen=300)

    def emit(self, record):
        self.items.append({"t": record.created, "level": record.levelname, "src": record.name,
                           "msg": record.getMessage()})


errors = ErrorLog()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger().addHandler(errors)
log = logging.getLogger("live")


class LiveServer:
    def __init__(self, cfg_path: Path | None = None):
        self.cfg = LiveConfig(cfg_path)
        self.library = Library(self.cfg)
        self.logic = LiveLogic(self.library, self.cfg.get)
        self.prep: Preparer | None = None
        self.overlays: set[WebSocket] = set()
        self.admins: set[WebSocket] = set()
        self.player = {"status": "idle", "item": None, "t": 0.0, "dur": 0.0, "last_progress": 0.0,
                       "paused": False, "started_at": 0.0, "pkg": None}
        self.overlay_stats = {"fps": 0, "connected": 0, "last_seen": 0}
        self.prep_jobs: dict[tuple[str, str], dict] = {}   # (track, key) → état
        self.fallback_recent: deque = deque(maxlen=10)
        self.tik: TikFinityClient | None = None
        self.tik_status = "désactivé"
        self.stats = {}
        self.bots_task: asyncio.Task | None = None
        self.started = time.time()
        self._dirty = True

    # ── réglages d'extrait → clé de cache
    def params(self) -> dict:
        ex = self.cfg.get("excerpt") or {}
        sep = self.cfg.get("separation") or {}
        return {"pre_drop": float(ex.get("pre_drop", 21)), "post_drop": float(ex.get("post_drop", 10)),
                "target": float(ex.get("target", 32)), "seed": 7,
                "separation": {"model": sep.get("model", "htdemucs"), "excerpt_only": bool(sep.get("excerpt_only", True)),
                               "precision": sep.get("precision", "fp16"), "overlap": float(sep.get("overlap", 0.25))}}

    def key(self) -> str:
        return package_key(self.params())

    def ready(self, track_id: str) -> bool:
        if not package_ready(self.cfg.cache_dir, track_id, self.key()):
            return False
        t = self.library.get(track_id)
        if t and t.get("clip"):
            # un clip a été ajouté après la préparation → on refait le paquet avec le clip en fond
            try:
                meta = json.loads((package_dir(self.cfg.cache_dir, track_id, self.key()) / "meta.json").read_text())
                return bool(meta.get("has_bg"))
            except Exception:
                return False
        return True

    def pkg_url(self, track_id: str) -> str:
        return f"/cache/tracks/{track_id}/{self.key()}/"

    # ── démarrage
    async def startup(self):
        n = await asyncio.to_thread(self.library.scan)
        log.info("bibliothèque : %d morceaux autorisés", n)
        self.prep = Preparer(ROOT, self.cfg.cache_dir)
        self.resolver = Resolver(self.cfg.get, self.library, self.cfg.library_dirs()[0],
                                 self.cfg.cache_dir / "resolve_cache.json")
        wl = self.cfg.cache_dir / "wishlist.json"
        if wl.exists():
            try:
                self.logic.missing = json.loads(wl.read_text(encoding="utf-8"))
            except Exception:
                pass
        if self.cfg.get("tikfinity", "enabled"):
            self.start_tikfinity()
        asyncio.create_task(self.loop())

    def start_tikfinity(self):
        if self.tik:
            self.tik.stop()
        self.tik = TikFinityClient(self.cfg.get("tikfinity", "url") or "ws://localhost:21213/",
                                   self.on_chat_event, self._tik_status)
        self.tik.start()

    def _tik_status(self, s):
        self.tik_status = s
        self._dirty = True
        if s.startswith("déconnecté"):
            log.warning("TikFinity : %s", s)

    # ── boucle principale (4 Hz) : préparation, lecture, surveillance, diffusion de l'état
    async def watch_library(self):
        """Dossier surveillé : tout nouveau fichier (son ou clip) est indexé puis préparé tout seul."""
        sig = await asyncio.to_thread(self.library.signature)
        if sig == getattr(self, "_lib_sig", None):
            return
        first = not hasattr(self, "_lib_sig")
        self._lib_sig = sig
        if first:
            return
        before = set(self.library.tracks)
        n = await asyncio.to_thread(self.library.scan)
        new = [t for tid, t in self.library.tracks.items() if tid not in before]
        if new:
            log.info("bibliothèque : %d nouveau(x) son(s) → %s", len(new), ", ".join(t["title"] for t in new))
            self.toast(f"{len(new)} nouveau(x) son(s) dans la bibliothèque", "ok")
        done = self.logic.fulfill_missing()
        if done:
            self._save_wishlist()
        for r in done:
            if r.item:
                self._req(self.library.get(r.item.track_id), priority=True)
                self.toast(r.text, "ok")
        self._dirty = True
        return n

    def _req(self, track: dict | None, priority: bool = False):
        if not track:
            return
        force = package_ready(self.cfg.cache_dir, track["id"], self.key()) and not self.ready(track["id"])
        self.prep.request(track, self.params(), self.key(), self._lrc(track["id"]), priority=priority, force=force)

    async def loop(self):
        last_stats = 0.0
        last_watch = 0.0
        while True:
            try:
                if time.time() - last_watch > 10:
                    last_watch = time.time()
                    await self.watch_library()
                await self.tick()
                if time.time() - last_stats > 2:
                    self.stats = await asyncio.to_thread(sysstats.snapshot)
                    last_stats = time.time()
                    self._dirty = True
                if self._dirty:
                    self._dirty = False
                    await self.broadcast_state()
            except Exception:
                log.exception("erreur dans la boucle principale")
            await asyncio.sleep(0.25)

    async def tick(self):
        key = self.key()
        # 1) état de préparation des éléments de la file
        for q in self.logic.queue:
            st = q.status
            if self.ready(q.track_id):
                q.status = "ready"
            elif self.prep.busy_with(q.track_id, key):
                q.status = "preparing"
            elif q.status != "error":
                q.status = "waiting"
                self._req(self.library.get(q.track_id))
            if st != q.status:
                self._dirty = True
        # priorité : d'abord les morceaux déjà séparés (prêts en quelques secondes), puis ceux
        # qui demandent Demucs — dans l'ordre de la file ; la lecture prend le 1er élément prêt
        order = sorted(self.logic.queue, key=lambda q: (not self._stems_cached(q.track_id),
                                                        self.logic.queue.index(q)))
        self.prep.reprioritize([(q.track_id, key) for q in order])
        if not self.logic.queue:
            self._prefetch_fallback()
        for ev in self.prep.pump():
            self._on_prep_event(ev)
        # 2) lecture : enchaînement, chien de garde
        p = self.player
        now = time.time()
        if p["status"] == "idle" and self.overlays:
            await self.play_next()
        elif p["status"] in ("intro", "playing") and not p["paused"] and self.overlays:
            silent = now - p["last_progress"]
            limit = 12 + (self.cfg.get("intro_seconds") or 2.5)
            if silent > limit:
                log.warning("aucune progression de l'overlay depuis %.0fs : on passe au suivant", silent)
                await self.play_next()

    def _stems_cached(self, track_id: str) -> bool:
        t = self.library.get(track_id)
        if not t:
            return False
        from .library import slugify

        return (ROOT / "work" / slugify(Path(t["path"]).stem) / "stems" / "vocals.wav").exists()

    def _lrc(self, track_id: str) -> str | None:
        p = self.library.lyrics_path(track_id)
        return str(p) if p else None

    def _fallback_pool(self) -> list[dict]:
        if not self.cfg.get("fallback", "enabled"):
            return []
        wanted = self.cfg.get("fallback", "tracks") or []
        pool = [t for t in self.library.all() if t.get("enabled", True)]
        if wanted:
            pool = [t for t in pool if t["id"] in wanted]
        return pool

    def _prefetch_fallback(self):
        pool = self._fallback_pool()
        n_ready = sum(1 for t in pool if self.ready(t["id"]))
        ahead = int(self.cfg.get("fallback", "prepare_ahead") or 3)
        if n_ready < ahead and not self.prep.pending and self.prep.inflight is None:
            todo = [t for t in pool if not self.ready(t["id"]) and
                    self.prep_jobs.get((t["id"], self.key()), {}).get("status") != "error"]
            if todo:
                self._req(todo[0])

    def _on_prep_event(self, ev: dict):
        self._dirty = True
        if ev.get("type") == "worker":
            if ev["status"] == "crashed":
                log.error("le processus de préparation s'est arrêté : redémarrage")
            return
        k = (ev["track_id"], ev["key"])
        self.prep_jobs[k] = {**self.prep_jobs.get(k, {}), **ev, "t": time.time()}
        if ev["status"] == "error":
            log.error("préparation échouée %s : %s", ev["track_id"], ev.get("error"))
            for q in self.logic.queue:
                if q.track_id == ev["track_id"]:
                    q.status, q.error = "error", ev.get("error", "")
            self.toast(f"Impossible de préparer « {ev['track_id']} »", "error")
        elif ev["status"] == "done":
            log.info("préparé %s en %ss", ev["track_id"], ev.get("elapsed"))

    # ── lecture
    async def play_next(self, reason: str = "auto"):
        item = self.logic.pop_next_ready()
        # éléments en erreur : retirés de la file pour ne pas bloquer
        bad = [q for q in self.logic.queue if q.status == "error"]
        for q in bad:
            self.logic.remove(q.id)
        if item is None:
            pool = [t for t in self._fallback_pool() if self.ready(t["id"])]
            recent = set(self.fallback_recent)
            fresh = [t for t in pool if t["id"] not in recent] or pool
            if fresh:
                t = random.choice(fresh)
                self.fallback_recent.append(t["id"])
                item = QueueItem(id=f"fb-{int(time.time() * 1000)}", track_id=t["id"], title=t["title"],
                                 artist=t["artist"], requester="", nickname="", requested_at=time.time(),
                                 status="ready", source="fallback")
        p = self.player
        if item is None:
            if p["status"] != "idle":
                p.update(status="idle", item=None, pkg=None)
                await self.send_overlays({"type": "idle"})
                self._dirty = True
            return
        self.logic.start(item)
        p.update(status="intro", item=item, t=0.0, dur=0.0, last_progress=time.time(), paused=False,
                 started_at=time.time(), pkg=self.pkg_url(item.track_id))
        await self.send_overlays(self.play_msg())
        # précharge le suivant
        nxt = next((q for q in self.logic.queue if q.status == "ready"), None)
        if nxt:
            await self.send_overlays({"type": "preload", "pkg": self.pkg_url(nxt.track_id)})
        self._dirty = True

    def play_msg(self, offset: float = 0.0) -> dict:
        it: QueueItem = self.player["item"]
        return {"type": "play", "item": it.public(), "pkg": self.player["pkg"], "offset": offset,
                "intro": float(self.cfg.get("intro_seconds") or 2.5) if offset <= 0 else 0.0,
                "settings": self.visual()}

    def visual(self) -> dict:
        v = dict(self.cfg.get("visual") or {})
        v["volume"] = float(self.cfg.get("volume") or 0.9)
        return v

    # ── chat
    async def on_chat_event(self, ev: dict):
        if ev["kind"] == "like":
            self.logic.likes = max(self.logic.likes + ev.get("count", 1), ev.get("total") or 0)
            self._dirty = True
            return
        await self.handle_chat(ev["user"], ev.get("nickname", ev["user"]), ev["text"])

    async def handle_chat(self, user: str, nickname: str, text: str) -> dict:
        res = self.logic.handle_chat(user, nickname, text)
        if res.kind == "ignored":
            return {"ok": False, "kind": "ignored"}
        if res.kind == "missing" and self.cfg.get("online", "enabled"):
            asyncio.create_task(self.resolve_request(res.data["user"], res.data["nickname"], res.data["query"]))
            self.toast(f"@{user} recherche de « {res.data['query'][:40]} »…", "info")
            self._dirty = True
            return {"ok": False, "kind": "searching", "text": "recherche en ligne"}
        if res.kind == "skip":
            self.toast(res.text, "info")
            await self.play_next("vote")
        elif res.text:
            self.toast(res.text, "ok" if res.ok else ("info" if res.kind == "missing" else "error"))
        if res.item:
            self._req(self.library.get(res.item.track_id), priority=len(self.logic.queue) == 1)
        self._dirty = True
        return {"ok": res.ok, "kind": res.kind, "text": res.text}

    async def resolve_request(self, user: str, nickname: str, query: str):
        """Son absent de la bibliothèque : identification en ligne, puis audio autorisé si possible."""
        from .library import norm

        key = norm(query)[:80]
        try:
            r = await self.resolver.resolve(query)
        except Exception as e:  # ne doit jamais casser le live
            log.exception("résolution « %s »", query)
            r = None
            self.toast(f"@{user} recherche impossible ({type(e).__name__})", "error")
        entry = self.logic.missing.get(key)
        if r and r.status in ("local", "fetched") and r.track_id:
            self.logic.missing.pop(key, None)
            res = self.logic.request(user, nickname, query, source="wish", track_id=r.track_id)
            if res.item:
                self._req(self.library.get(res.item.track_id), priority=len(self.logic.queue) == 1)
                how = "trouvé en ligne (" + r.audio["provider"] + ")" if r.status == "fetched" else "trouvé"
                self.toast(f"@{user} {res.item.title} ({res.item.artist}) {how} · position {len(self.logic.queue)}", "ok")
            else:
                self.toast(res.text, "error")
        elif r and r.status == "wishlist" and entry is not None:
            idt = r.identified or {}
            entry.update(identified=idt, query=f"{idt.get('title', '')} {idt.get('artist', '')}".strip() or query,
                         raw=query, message=r.message)
            # même morceau demandé avec d'autres mots → un seul souhait (spectateurs et compteur cumulés)
            same = [k for k, e in self.logic.missing.items() if k != key and (e.get("identified") or {}).get("title") == idt.get("title")
                    and (e.get("identified") or {}).get("artist") == idt.get("artist")]
            for k in same:
                other = self.logic.missing.pop(k)
                entry["count"] += other["count"]
                entry["users"] += [u for u in other["users"] if u[0] not in [x[0] for x in entry["users"]]]
                entry["first"] = min(entry["first"], other["first"])
            self.toast(f"@{user} « {idt.get('title')} » de {idt.get('artist')} identifié — pas encore dispo, ajouté aux souhaits", "info")
        elif r and r.status == "unknown":
            if entry is not None:
                entry["message"] = r.message
            self.toast(f"@{user} « {query[:40]} » introuvable", "error")
        elif r and r.status == "error":
            self.toast(f"@{user} recherche en ligne indisponible, ajouté aux souhaits", "error")
        self._save_wishlist()
        self._dirty = True

    def _save_wishlist(self):
        try:
            (self.cfg.cache_dir / "wishlist.json").write_text(
                json.dumps(self.logic.missing, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def toast(self, text: str, kind: str = "info"):
        asyncio.create_task(self.send_all({"type": "toast", "text": text, "kind": kind}))

    # ── diffusion
    def state(self) -> dict:
        p = self.player
        it = p["item"]
        jobs = {f"{k[0]}": v for k, v in self.prep_jobs.items() if k[1] == self.key()}
        return {
            "type": "state",
            "player": {"status": p["status"], "paused": p["paused"], "t": p["t"], "dur": p["dur"],
                       "item": it.public() if it else None},
            "queue": [q.public() for q in self.logic.queue],
            "requests": self.logic.total_requests, "likes": self.logic.likes,
            "votes": len(self.logic.votes), "votes_needed": self.logic.votes_needed(),
            "help": HELP_TEXT, "settings": self.visual(),
            "prep": {"inflight": self.prep.inflight["track_id"] if self.prep and self.prep.inflight else None,
                     "pending": [j["track_id"] for j in self.prep.pending] if self.prep else [],
                     "device": self.prep.info if self.prep else {}, "jobs": jobs},
            "stats": {**self.stats, "overlay_fps": self.overlay_stats["fps"],
                      "overlays": len(self.overlays), "uptime": int(time.time() - self.started)},
            "tikfinity": self.tik_status, "excerpt": self.cfg.get("excerpt"),
            "missing": len(self.logic.missing),
            "online": {"enabled": bool(self.cfg.get("online", "enabled")),
                       **(self.resolver.stats if getattr(self, "resolver", None) else {})},
        }

    async def broadcast_state(self):
        st = self.state()
        await self.send_all(st)

    async def _send(self, conns: set, msg: dict):
        dead = []
        data = json.dumps(msg, ensure_ascii=False, default=str)
        for ws in list(conns):
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            conns.discard(ws)

    async def send_overlays(self, msg):
        await self._send(self.overlays, msg)

    async def send_all(self, msg):
        await self._send(self.overlays, msg)
        await self._send(self.admins, msg)

    # ── messages de l'overlay
    async def on_overlay_msg(self, msg: dict):
        p = self.player
        it = p["item"]
        typ = msg.get("type")
        if typ == "progress" and it and msg.get("item_id") == it.id:
            p.update(t=float(msg.get("t", 0)), dur=float(msg.get("dur", 0)), last_progress=time.time())
            if p["status"] == "intro" and msg.get("phase") == "playing":
                p["status"] = "playing"
            self.overlay_stats["fps"] = msg.get("fps", 0)
            self._dirty = True
        elif typ == "ended" and it and msg.get("item_id") == it.id:
            await self.play_next()
        elif typ == "error":
            log.error("overlay : %s", msg.get("error"))
            if it and msg.get("item_id") == it.id:
                await self.play_next()
        elif typ == "fps":
            self.overlay_stats["fps"] = msg.get("fps", 0)


def create_app(cfg_path: Path | None = None) -> FastAPI:
    srv = LiveServer(cfg_path)
    app = FastAPI(title="StemViz LIVE")
    app.state.srv = srv

    @app.on_event("startup")
    async def _startup():
        await srv.startup()

    @app.on_event("shutdown")
    async def _shutdown():
        if srv.prep:
            srv.prep.stop()

    app.mount("/cache", StaticFiles(directory=str(srv.cfg.cache_dir)), name="cache")
    app.mount("/web", StaticFiles(directory=str(WEB / "dist")), name="web")

    def check_admin(request: Request):
        tok = srv.cfg.get("admin_token") or ""
        if tok and request.query_params.get("token") != tok and request.headers.get("x-token") != tok:
            raise HTTPException(403, "token admin requis")

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return '<meta http-equiv="refresh" content="0; url=/overlay">'

    @app.get("/overlay")
    async def overlay():
        return FileResponse(WEB / "overlay.html")

    @app.get("/admin")
    async def admin(request: Request):
        check_admin(request)
        return FileResponse(WEB / "admin.html")

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        role = ws.query_params.get("role", "overlay")
        if role == "admin":
            tok = srv.cfg.get("admin_token") or ""
            if tok and ws.query_params.get("token") != tok:
                await ws.close(code=4403)
                return
        await ws.accept()
        conns = srv.admins if role == "admin" else srv.overlays
        conns.add(ws)
        try:
            await ws.send_text(json.dumps(srv.state(), default=str))
            if role == "overlay" and srv.player["item"] is not None:
                # reprise après rechargement / reconnexion : on repart là où on en était
                p = srv.player
                off = p["t"] if p["status"] == "playing" else 0.0
                await ws.send_text(json.dumps(srv.play_msg(offset=off), default=str))
                if p["paused"]:
                    await ws.send_text(json.dumps({"type": "pause"}))
            while True:
                msg = json.loads(await ws.receive_text())
                if role == "overlay":
                    await srv.on_overlay_msg(msg)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("websocket %s", role)
        finally:
            conns.discard(ws)

    # ── API (chat / simulateur / TikFinity webhooks)
    @app.post("/api/chat")
    async def api_chat(body: dict):
        if body.get("kind") == "like" or body.get("likes"):
            await srv.on_chat_event({"kind": "like", "count": int(body.get("likes") or body.get("count") or 1)})
            return {"ok": True}
        return await srv.handle_chat(str(body.get("user", "")), str(body.get("nickname", "")), str(body.get("text", "")))

    # ── API admin
    adm = "/api/admin"

    @app.get(adm + "/state")
    async def a_state(request: Request):
        check_admin(request)
        return srv.state()

    @app.get(adm + "/library")
    async def a_library(request: Request, q: str = ""):
        check_admin(request)
        tracks = srv.library.all()
        if q:
            ids = [t["id"] for _, t in srv.library.search(q, 50)]
            tracks = [srv.library.get(i) for i in ids]
        key = srv.key()
        return [{**t, "ready": srv.ready(t["id"]), "lyrics": bool(srv.library.lyrics_path(t["id"])),
                 "job": srv.prep_jobs.get((t["id"], key), {}).get("status")} for t in tracks]

    @app.post(adm + "/library/scan")
    async def a_scan(request: Request):
        check_admin(request)
        n = await asyncio.to_thread(srv.library.scan)
        srv._dirty = True
        return {"tracks": n}

    @app.post(adm + "/library/upload")
    async def a_upload(request: Request, file: UploadFile = File(...)):
        check_admin(request)
        name = Path(file.filename or "morceau.mp3").name
        if Path(name).suffix.lower() not in {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".lrc", ".mp4", ".mov", ".mkv", ".webm"}:
            raise HTTPException(400, "format non pris en charge")
        dst = srv.cfg.library_dirs()[0] / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "wb") as f:
            shutil.copyfileobj(file.file, f)
        await srv.watch_library()
        return {"ok": True, "file": name}

    @app.post(adm + "/library/{tid}/prepare")
    async def a_prepare(request: Request, tid: str):
        check_admin(request)
        t = srv.library.get(tid)
        if not t:
            raise HTTPException(404)
        srv._req(t)
        return {"ok": True}

    @app.post(adm + "/library/prepare_all")
    async def a_prepare_all(request: Request):
        """Prépare toute la bibliothèque en arrière-plan (après la file d'attente)."""
        check_admin(request)
        n = 0
        for t in srv.library.all():
            if t.get("enabled", True) and not srv.ready(t["id"]):
                srv._req(t)
                n += 1
        return {"ok": True, "queued": n}

    @app.get(adm + "/missing")
    async def a_missing(request: Request):
        check_admin(request)
        return sorted(srv.logic.missing.values(), key=lambda e: (-e["count"], -e["last"]))

    @app.delete(adm + "/missing/{key}")
    async def a_missing_del(request: Request, key: str):
        check_admin(request)
        srv.logic.missing.pop(key, None)
        return {"ok": True}

    @app.post(adm + "/library/{tid}/enabled")
    async def a_enable(request: Request, tid: str, body: dict):
        check_admin(request)
        srv.library.set_enabled(tid, bool(body.get("enabled", True)))
        return {"ok": True}

    @app.delete(adm + "/library/{tid}/cache")
    async def a_uncache(request: Request, tid: str):
        check_admin(request)
        d = srv.cfg.cache_dir / "tracks" / tid
        if d.exists():
            shutil.rmtree(d)
        return {"ok": True}

    @app.post(adm + "/queue")
    async def a_queue_add(request: Request, body: dict):
        check_admin(request)
        res = srv.logic.request("admin", "admin", body.get("query", ""), source="admin",
                                track_id=body.get("track_id"))
        if res.item:
            srv._req(srv.library.get(res.item.track_id))
        srv._dirty = True
        return {"ok": res.ok, "text": res.text}

    @app.post(adm + "/queue/{item_id}/move")
    async def a_move(request: Request, item_id: str, body: dict):
        check_admin(request)
        srv.logic.move(item_id, int(body.get("delta", 0)))
        srv._dirty = True
        return {"ok": True}

    @app.post(adm + "/queue/reorder")
    async def a_reorder(request: Request, body: dict):
        check_admin(request)
        srv.logic.reorder(body.get("ids", []))
        srv._dirty = True
        return {"ok": True}

    @app.delete(adm + "/queue/{item_id}")
    async def a_remove(request: Request, item_id: str):
        check_admin(request)
        srv.logic.remove(item_id)
        srv._dirty = True
        return {"ok": True}

    @app.post(adm + "/player/{action}")
    async def a_player(request: Request, action: str):
        check_admin(request)
        p = srv.player
        if action == "skip":
            await srv.play_next("admin")
        elif action == "pause":
            p["paused"] = True
            await srv.send_overlays({"type": "pause"})
        elif action == "resume":
            p["paused"] = False
            p["last_progress"] = time.time()
            await srv.send_overlays({"type": "resume"})
        elif action == "restart_worker":
            srv.prep.restart()
        else:
            raise HTTPException(400)
        srv._dirty = True
        return {"ok": True}

    @app.post(adm + "/settings")
    async def a_settings(request: Request, body: dict):
        check_admin(request)
        srv.cfg.update(body)
        if "tikfinity" in body:
            if srv.cfg.get("tikfinity", "enabled"):
                srv.start_tikfinity()
            elif srv.tik:
                srv.tik.stop()
                srv.tik_status = "désactivé"
        await srv.send_overlays({"type": "settings", "settings": srv.visual()})
        srv._dirty = True
        return srv.cfg.data

    @app.get(adm + "/settings")
    async def a_get_settings(request: Request):
        check_admin(request)
        return srv.cfg.data

    @app.get(adm + "/errors")
    async def a_errors(request: Request):
        check_admin(request)
        return list(errors.items)[-150:]

    @app.get(adm + "/chat")
    async def a_chatlog(request: Request):
        check_admin(request)
        return list(srv.logic.chat_log)[-80:]

    @app.post(adm + "/bots")
    async def a_bots(request: Request, body: dict):
        """Simulateur : des spectateurs virtuels envoient des commandes en continu."""
        check_admin(request)
        if srv.bots_task:
            srv.bots_task.cancel()
            srv.bots_task = None
        if body.get("enabled"):
            rate = float(body.get("per_minute", 20))
            srv.bots_task = asyncio.create_task(bots_loop(srv, rate))
        return {"ok": True, "enabled": bool(srv.bots_task)}

    @app.get("/api/health")
    async def health():
        return JSONResponse({"ok": True, "status": srv.player["status"], "queue": len(srv.logic.queue),
                             "worker": srv.prep.alive() if srv.prep else False})

    return app


async def bots_loop(srv: LiveServer, per_minute: float):
    names = ["luna_92", "kevin.dz", "inesss", "mehdi_off", "sarah.b", "yanis75", "nora_x", "zak.music",
             "lea.wsh", "amine13", "jul_fan", "melo.dy"]
    while True:
        await asyncio.sleep(max(0.5, 60.0 / max(per_minute, 0.1)) * random.uniform(0.5, 1.5))
        tracks = srv.library.all()
        user = random.choice(names)
        r = random.random()
        if r < 0.45 and tracks:
            t = random.choice(tracks)
            words = (t["title"] + " " + t["artist"]).split()
            text = "!son " + " ".join(words[: random.randint(1, len(words))])
        elif r < 0.55:
            text = "!next"
        elif r < 0.62:
            text = "!file"
        elif r < 0.66:
            text = "!help"
        elif r < 0.85:
            await srv.on_chat_event({"kind": "like", "count": random.randint(1, 15)})
            continue
        else:
            text = random.choice(["trop lourd ce son", "🔥🔥", "wsh", "met du jul", "incroyable le visuel"])
        await srv.handle_chat(user, user, text)
