"""Tests de la logique du LIVE (sans serveur) : commandes, anti-spam, doublons, votes, recherche."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from live.library import norm, parse_lrc  # noqa: E402
from live.logic import LiveLogic  # noqa: E402
from live.tikfinity import parse_event  # noqa: E402


class FakeLib:
    def __init__(self):
        self.t = {
            "petunias": {"id": "petunias", "title": "Pétunias", "artist": "Werenoi", "file": "Werenoi - Pétunias.mp3", "enabled": True},
            "jalouse": {"id": "jalouse", "title": "Jalouse", "artist": "Werenoi", "file": "Jalouse.mp3", "enabled": True},
            "capella": {"id": "capella", "title": "Capella", "artist": "LATACHE1.7", "file": "Capella.mp3", "enabled": True},
            "ensemble": {"id": "ensemble", "title": "Ensemble", "artist": "GIMS", "file": "GIMS - Ensemble.mp3", "enabled": False},
        }
        from live.library import Library

        self.search = lambda q, limit=5: Library.search(self, q, limit)
        self.match = lambda q, threshold=0.55: Library.match(self, q, threshold)

    @property
    def tracks(self):
        return self.t

    def get(self, i):
        return self.t.get(i)


SETTINGS = {"limits": {"max_queue": 5, "per_user_pending": 2, "user_cooldown_s": 20, "msg_burst": 5,
                       "msg_window_s": 10, "replay_block_min": 20}, "vote": {"min_votes": 3, "ratio": 0.3}}


def getter(*k):
    d = SETTINGS
    for x in k:
        d = d.get(x) if isinstance(d, dict) else None
    return d


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make():
    c = Clock()
    return LiveLogic(FakeLib(), getter, clock=c), c


def test_search_tolerant():
    lib = FakeLib()
    assert lib.match("petunias werenoi")["id"] == "petunias"
    assert lib.match("PÉTUNIAS")["id"] == "petunias"
    assert lib.match("werenoi jalouse")["id"] == "jalouse"
    assert lib.match("capela")["id"] == "capella"          # faute de frappe
    assert lib.match("chanson inconnue de quelqu'un") is None
    assert lib.match("ensemble gims") is None or lib.match("ensemble gims")["id"] != "ensemble"  # désactivé
    assert norm("Werenoi (ft. Maes) - Selfie [Clip Officiel]") == "werenoi maes selfie"


def test_request_and_duplicates():
    L, c = make()
    r = L.handle_chat("alice", "Alice", "!son petunias werenoi")
    assert r.ok and r.kind == "queued" and L.queue[0].track_id == "petunias"
    r = L.handle_chat("bob", "Bob", "!son pétunias")
    assert not r.ok and "déjà dans la file" in r.text
    r = L.handle_chat("bob", "Bob", "!son truc introuvable xyz")
    assert not r.ok and r.kind == "missing" and "souhaits" in r.text
    r = L.handle_chat("bob", "Bob", "!son")
    assert not r.ok


def test_wishlist_fulfilled_when_track_added():
    L, c = make()
    r = L.handle_chat("karim", "Karim", "!son criminel mouska")
    assert r.kind == "missing" and len(L.missing) == 1
    L.handle_chat("lina", "Lina", "!son Criminel Mouska")      # même souhait, 2e spectateur
    e = next(iter(L.missing.values()))
    assert e["count"] == 2 and [u for u, _ in e["users"]] == ["karim", "lina"]
    assert L.fulfill_missing() == []                          # toujours absent
    L.library.t["criminel"] = {"id": "criminel", "title": "Criminel", "artist": "Mouska", "file": "c.mp3", "enabled": True}
    done = L.fulfill_missing()
    assert len(done) == 1 and done[0].ok and L.queue[-1].requester == "karim" and not L.missing
    assert "vient d'arriver" in done[0].text


def test_cooldown_and_per_user_limit():
    L, c = make()
    assert L.handle_chat("alice", "a", "!son jalouse").ok
    r = L.handle_chat("alice", "a", "!son capella")
    assert not r.ok and "attends" in r.text
    c.t += 21
    assert L.handle_chat("alice", "a", "!son capella").ok
    c.t += 21
    L.library.t["x"] = {"id": "x", "title": "Xylo", "artist": "Test", "file": "x.mp3", "enabled": True}
    r = L.handle_chat("alice", "a", "!son xylo test")
    assert not r.ok and "déjà 2" in r.text


def test_spam_rate_limit():
    L, c = make()
    kinds = [L.handle_chat("spam", "s", "!help").kind for _ in range(8)]
    assert kinds[:5] == ["help"] * 5 and set(kinds[5:]) == {"ignored"}
    c.t += 11
    assert L.handle_chat("spam", "s", "!help").kind == "help"


def test_replay_block_and_queue_full():
    L, c = make()
    L.handle_chat("a", "a", "!son jalouse")
    item = L.pop_next_ready() or L.queue.pop(0)
    L.start(item)
    L.now = None
    r = L.handle_chat("b", "b", "!son jalouse")
    assert not r.ok and "vient de passer" in r.text
    c.t += 21 * 60
    assert L.handle_chat("b", "b", "!son jalouse").ok
    for i in range(10):
        L.library.t[f"t{i}"] = {"id": f"t{i}", "title": f"Titre{i}", "artist": f"Artiste{i}", "file": "f", "enabled": True}
        L.request(f"u{i}", "u", f"titre{i} artiste{i}", source="admin")
    assert len(L.queue) == 5


def test_votes():
    L, c = make()
    L.handle_chat("a", "a", "!son jalouse")
    L.start(L.queue.pop(0))
    for u in ["u1", "u2", "u3", "u4", "u5", "u6", "u7", "u8", "u9", "u10"]:
        L.handle_chat(u, u, "salut")
    need = L.votes_needed()
    assert need == 4   # 11 spectateurs actifs × 30 % → 4 (min 3)
    res = [L.handle_chat(f"u{i}", "x", "!next").kind for i in range(1, 5)]
    assert res == ["vote", "vote", "vote", "skip"]
    assert L.handle_chat("u1", "x", "!next").kind in ("skip", "vote")  # un même vote ne compte qu'une fois
    assert len(L.votes) == 4


def test_queue_ops():
    L, c = make()
    for u, q in [("a", "jalouse"), ("b", "capella"), ("c", "petunias")]:
        L.handle_chat(u, u, "!son " + q)
    ids = [q.id for q in L.queue]
    L.move(ids[2], -2)
    assert L.queue[0].id == ids[2]
    L.reorder(ids)
    assert [q.id for q in L.queue] == ids
    assert L.remove(ids[1]) and len(L.queue) == 2
    assert "Jalouse" in L.handle_chat("z", "z", "!file").text


def test_tikfinity_parse():
    e = parse_event('{"event":"chat","data":{"uniqueId":"bob","nickname":"Bob","comment":"!son jalouse"}}')
    assert e == {"kind": "chat", "user": "bob", "nickname": "Bob", "text": "!son jalouse"}
    e = parse_event({"event": "like", "data": {"uniqueId": "x", "likeCount": 15, "totalLikeCount": 300}})
    assert e["kind"] == "like" and e["count"] == 15 and e["total"] == 300
    assert parse_event("pas du json") is None and parse_event('{"event":"gift"}') is None


def test_lrc(tmp=Path("/tmp")):
    p = tmp / "stemviz_test.lrc"
    p.write_text("[ar:X]\n[00:12.50]Première ligne\n[01:02.00][01:30.25]Refrain\n", encoding="utf-8")
    assert parse_lrc(p) == [[12.5, "Première ligne"], [62.0, "Refrain"], [90.25, "Refrain"]]


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"OK ({n} tests)")
