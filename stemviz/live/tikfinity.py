"""Connexion au chat du live via TikFinity (WebSocket local de l'application TikFinity Desktop).

TikFinity relaie les événements du live (chat, likes…) sur ws://localhost:21213/ au format
{"event": "chat", "data": {"uniqueId": …, "nickname": …, "comment": …}}. Reconnexion automatique.
Toute autre source compatible peut aussi envoyer des messages via POST /api/chat.
"""
from __future__ import annotations

import asyncio
import json
import logging

log = logging.getLogger("live.tikfinity")


def parse_event(raw) -> dict | None:
    """Normalise un événement → {"kind": "chat"|"like", …} ou None."""
    try:
        msg = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except Exception:
        return None
    if not isinstance(msg, dict):
        return None
    ev = str(msg.get("event") or msg.get("type") or "").lower()
    d = msg.get("data") if isinstance(msg.get("data"), dict) else msg
    user = d.get("uniqueId") or d.get("username") or d.get("user") or ""
    nick = d.get("nickname") or d.get("displayName") or user
    if ev in ("chat", "comment", "message"):
        text = d.get("comment") or d.get("message") or d.get("text") or ""
        return {"kind": "chat", "user": str(user), "nickname": str(nick), "text": str(text)}
    if ev in ("like", "likes"):
        return {"kind": "like", "user": str(user), "count": int(d.get("likeCount") or 1),
                "total": int(d.get("totalLikeCount") or 0)}
    return None


class TikFinityClient:
    def __init__(self, url: str, on_event, on_status):
        self.url, self.on_event, self.on_status = url, on_event, on_status
        self.task: asyncio.Task | None = None
        self.status = "arrêté"

    def _set(self, s):
        self.status = s
        self.on_status(s)

    async def _run(self):
        import websockets

        delay = 1.0
        while True:
            try:
                self._set("connexion…")
                async with websockets.connect(self.url, open_timeout=5, ping_interval=20) as ws:
                    self._set("connecté")
                    delay = 1.0
                    async for raw in ws:
                        ev = parse_event(raw)
                        if ev:
                            await self.on_event(ev)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._set(f"déconnecté ({type(e).__name__}) — nouvel essai dans {int(delay)}s")
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2)

    def start(self):
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._run())

    def stop(self):
        if self.task:
            self.task.cancel()
        self._set("arrêté")
