"""Logique pure du live (testable sans serveur) : file d'attente, commandes du chat, anti-spam, votes."""
from __future__ import annotations

import math
import re
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field

HELP_TEXT = "!son titre artiste · !file · !next (vote pour passer) · !help"


@dataclass
class QueueItem:
    id: str
    track_id: str
    title: str
    artist: str
    requester: str            # @pseudo (uniqueId)
    nickname: str
    requested_at: float
    status: str = "waiting"   # waiting | preparing | ready | error
    error: str = ""
    source: str = "chat"      # chat | admin | fallback

    def public(self) -> dict:
        return asdict(self)


@dataclass
class Result:
    ok: bool
    kind: str                 # queued | queue | help | vote | skip | ignored | error
    text: str = ""            # message à afficher (toast)
    item: QueueItem | None = None
    data: dict = field(default_factory=dict)


class LiveLogic:
    def __init__(self, library, settings_getter, clock=time.time):
        self.library = library
        self.get = settings_getter          # get("limits", "max_queue")
        self.clock = clock
        self.queue: list[QueueItem] = []
        self.history: deque = deque(maxlen=200)    # (track_id, played_at)
        self.now: QueueItem | None = None
        self.user_msgs: dict[str, deque] = {}
        self.user_last_request: dict[str, float] = {}
        self.active_users: dict[str, float] = {}
        self.votes: set[str] = set()
        self.total_requests = 0
        self.likes = 0
        self.chat_log: deque = deque(maxlen=150)
        self.missing: dict[str, dict] = {}      # demandes introuvables (liste de souhaits)

    # ── utilitaires
    def _lim(self, key, default):
        v = self.get("limits", key)
        return default if v is None else v

    def _rate_ok(self, user: str) -> bool:
        now = self.clock()
        win = float(self._lim("msg_window_s", 10))
        dq = self.user_msgs.setdefault(user, deque())
        while dq and now - dq[0] > win:
            dq.popleft()
        if len(dq) >= int(self._lim("msg_burst", 5)):
            return False
        dq.append(now)
        return True

    def votes_needed(self) -> int:
        now = self.clock()
        active = sum(1 for t in self.active_users.values() if now - t < 300)
        ratio = float(self.get("vote", "ratio") or 0.3)
        return max(int(self.get("vote", "min_votes") or 3), math.ceil(active * ratio))

    # ── messages du chat
    def handle_chat(self, user: str, nickname: str, text: str) -> Result:
        user = (user or "anonyme").strip().lstrip("@")[:40]
        nickname = (nickname or user)[:40]
        text = (text or "").strip()[:200]
        self.active_users[user] = self.clock()
        self.chat_log.append({"t": self.clock(), "user": user, "text": text})
        m = re.match(r"^[!/](\w+)\s*(.*)$", text)
        if not m:
            return Result(False, "ignored")
        cmd, arg = m.group(1).lower(), m.group(2).strip()
        if not self._rate_ok(user):
            return Result(False, "ignored", data={"reason": "spam"})
        if cmd in ("son", "sr", "song", "music", "musique", "play"):
            return self.request(user, nickname, arg)
        if cmd in ("file", "queue", "q", "liste"):
            return Result(True, "queue", self.queue_text())
        if cmd in ("next", "skip", "suivant"):
            return self.vote_next(user)
        if cmd in ("help", "aide", "commandes"):
            return Result(True, "help", HELP_TEXT)
        return Result(False, "ignored")

    def queue_text(self) -> str:
        if not self.queue:
            return "File vide — tape !son titre artiste"
        parts = [f"{i + 1}. {q.title} ({q.artist}) @{q.requester}" for i, q in enumerate(self.queue[:5])]
        more = f" +{len(self.queue) - 5}" if len(self.queue) > 5 else ""
        return " · ".join(parts) + more

    def request(self, user: str, nickname: str, query: str, source: str = "chat",
                track_id: str | None = None) -> Result:
        now = self.clock()
        if source == "chat":
            if not query:
                return Result(False, "error", f"@{user} écris : !son titre artiste")
            last = self.user_last_request.get(user)
            cd = float(self._lim("user_cooldown_s", 20))
            if last is not None and now - last < cd:
                return Result(False, "error", f"@{user} attends {int(cd - (now - last)) + 1}s avant une autre demande")
            pending = sum(1 for q in self.queue if q.requester == user)
            if pending >= int(self._lim("per_user_pending", 2)):
                return Result(False, "error", f"@{user} tu as déjà {pending} demande(s) en attente")
        if len(self.queue) >= int(self._lim("max_queue", 25)):
            return Result(False, "error", "File pleine, réessaie dans quelques minutes")
        track = self.library.get(track_id) if track_id else self.library.match(query)
        if not track:
            if source == "chat":
                self.note_missing(user, nickname, query)
                return Result(False, "missing", f"@{user} « {query[:40]} » pas encore dispo — ajouté aux souhaits",
                              data={"query": query, "user": user, "nickname": nickname})
            return Result(False, "error", f"« {query[:40]} » n'est pas dans la bibliothèque")
        if not track.get("enabled", True):
            return Result(False, "error", f"@{user} ce morceau n'est pas disponible")
        # doublons : déjà en lecture, déjà dans la file, ou joué récemment
        if self.now and self.now.track_id == track["id"] and self.now.source != "fallback":
            return Result(False, "error", f"@{user} « {track['title']} » passe déjà")
        if any(q.track_id == track["id"] for q in self.queue):
            return Result(False, "error", f"@{user} « {track['title']} » est déjà dans la file")
        block = float(self._lim("replay_block_min", 20)) * 60
        if source == "chat" and any(tid == track["id"] and now - t < block for tid, t in self.history):
            return Result(False, "error", f"@{user} « {track['title']} » vient de passer, choisis-en un autre")
        item = QueueItem(id=uuid.uuid4().hex[:10], track_id=track["id"], title=track["title"],
                         artist=track["artist"], requester=user, nickname=nickname, requested_at=now,
                         source=source)
        self.queue.append(item)
        self.user_last_request[user] = now
        self.total_requests += 1
        pos = len(self.queue)
        return Result(True, "queued", f"@{user} → {track['title']} ({track['artist']}) · position {pos}", item)

    def note_missing(self, user: str, nickname: str, query: str):
        from .library import norm

        k = norm(query)[:80]
        if not k:
            return
        e = self.missing.setdefault(k, {"key": k, "query": query[:80], "users": [], "count": 0,
                                        "first": self.clock(), "last": self.clock()})
        e["count"] += 1
        e["last"] = self.clock()
        if user not in [u for u, _ in e["users"]]:
            e["users"].append((user, nickname))

    def fulfill_missing(self) -> list[Result]:
        """Après l'ajout de sons : les souhaits qui correspondent passent dans la file,
        au nom du premier spectateur qui les avait demandés."""
        done = []
        for k, e in list(self.missing.items()):
            t = self.library.match(e["query"])
            if not t:
                continue
            user, nick = e["users"][0] if e["users"] else ("live", "live")
            r = self.request(user, nick, e["query"], source="wish", track_id=t["id"])
            del self.missing[k]
            if r.ok:
                r.text = f"@{user} ta demande « {t['title']} » vient d'arriver ! · position {len(self.queue)}"
            done.append(r)
        return done

    def vote_next(self, user: str) -> Result:
        if not self.now:
            return Result(False, "ignored")
        self.votes.add(user)
        need = self.votes_needed()
        if len(self.votes) >= need:
            return Result(True, "skip", f"Vote validé ({len(self.votes)}/{need}) : on passe !")
        return Result(True, "vote", f"Vote !next : {len(self.votes)}/{need}")

    # ── lecture
    def start(self, item: QueueItem):
        self.now = item
        self.votes = set()
        if item.source != "fallback":   # la playlist de secours ne bloque pas les demandes
            self.history.append((item.track_id, self.clock()))

    def pop_next_ready(self) -> QueueItem | None:
        for i, q in enumerate(self.queue):
            if q.status == "ready":
                return self.queue.pop(i)
        return None

    def remove(self, item_id: str) -> bool:
        n = len(self.queue)
        self.queue = [q for q in self.queue if q.id != item_id]
        return len(self.queue) != n

    def move(self, item_id: str, delta: int) -> bool:
        idx = next((i for i, q in enumerate(self.queue) if q.id == item_id), None)
        if idx is None:
            return False
        j = max(0, min(len(self.queue) - 1, idx + delta))
        self.queue.insert(j, self.queue.pop(idx))
        return True

    def reorder(self, ids: list[str]):
        rank = {i: k for k, i in enumerate(ids)}
        self.queue.sort(key=lambda q: rank.get(q.id, 10_000))
