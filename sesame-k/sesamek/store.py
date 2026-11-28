"""sqlite ledger (thread-safe via lock) + in-memory event bus for SSE."""
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY, resource TEXT, sompi INTEGER, expires INTEGER,
  used INTEGER DEFAULT 0, txid TEXT);
CREATE TABLE IF NOT EXISTS payments(txid TEXT PRIMARY KEY, request_id TEXT, resource TEXT, sompi INTEGER,
  ts REAL, latency_ms INTEGER, mode TEXT, accepted INTEGER);
CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, ts REAL, json TEXT, hash TEXT, batch_id INTEGER);
CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, root TEXT, leaves TEXT, txid TEXT);
"""


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)
        self.events: list[dict] = []
        self.seq = 0                       # monotonically increasing event id (never reused after a trim)

    # events
    def emit(self, kind, data):
        self.events.append({"i": self.seq, "ts": time.time(), "kind": kind, "data": data})
        self.seq += 1
        if len(self.events) > 2000:
            del self.events[:500]
        return self.events[-1]

    def events_since(self, since):
        """Events with i >= since (ids are increasing, so bisect on the list)."""
        ev = self.events
        lo, hi = 0, len(ev)
        while lo < hi:
            mid = (lo + hi) // 2
            if ev[mid]["i"] < since:
                lo = mid + 1
            else:
                hi = mid
        return ev[lo:]

    # challenges
    MAX_LIVE_CHALLENGES = 2000        # unused + unexpired rows; beyond this new challenges are refused (429)
    USED_KEEP_S = 86400               # used rows kept for replay protection, then purged

    def new_challenge(self, rid, resource, sompi, ttl):
        """Insert a challenge after purging stale rows. Returns False when the live cap is reached."""
        now = int(time.time())
        with self.lock:
            self.db.execute("DELETE FROM challenges WHERE (used=0 AND expires<?) OR (used=1 AND expires<?)",
                            (now, now - self.USED_KEEP_S))
            live = self.db.execute("SELECT COUNT(*) n FROM challenges WHERE used=0").fetchone()["n"]
            if live >= self.MAX_LIVE_CHALLENGES:
                self.db.commit()
                return False
            self.db.execute("INSERT INTO challenges(id,resource,sompi,expires) VALUES(?,?,?,?)",
                            (rid, resource, sompi, now + ttl))
            self.db.commit()
        return True

    def get_challenge(self, rid):
        with self.lock:
            r = self.db.execute("SELECT * FROM challenges WHERE id=?", (rid,)).fetchone()
        return dict(r) if r else None

    def consume(self, rid, txid):
        """Atomic: returns True only for the first successful consumer of this challenge/txid."""
        with self.lock:
            try:
                cur = self.db.execute("UPDATE challenges SET used=1, txid=? WHERE id=? AND used=0 AND expires>=?",
                                      (txid, rid, int(time.time())))
                if cur.rowcount != 1:
                    self.db.rollback()
                    return False
                self.db.commit()
                return True
            except sqlite3.Error:
                self.db.rollback()
                return False

    def add_payment(self, txid, rid, resource, sompi, latency_ms, mode, accepted):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO payments VALUES(?,?,?,?,?,?,?,?)",
                            (txid, rid, resource, sompi, time.time(), latency_ms, mode, int(accepted)))
            self.db.commit()

    def txid_seen(self, txid):
        with self.lock:
            return self.db.execute("SELECT 1 FROM payments WHERE txid=?", (txid,)).fetchone() is not None

    def spent_last_hour(self):
        with self.lock:
            r = self.db.execute("SELECT COALESCE(SUM(sompi),0) s FROM payments WHERE ts>?", (time.time() - 3600,)).fetchone()
        return r["s"]

    def payments(self, limit=50):
        with self.lock:
            rows = self.db.execute("SELECT * FROM payments ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # decisions / batches
    def add_decision(self, did, ts, dec_json, h):
        with self.lock:
            self.db.execute("INSERT INTO decisions(id,ts,json,hash) VALUES(?,?,?,?)", (did, ts, dec_json, h))
            self.db.commit()

    def get_decision(self, did):
        with self.lock:
            r = self.db.execute("SELECT * FROM decisions WHERE id=?", (did,)).fetchone()
        return dict(r) if r else None

    def decisions(self, limit=50):
        with self.lock:
            rows = self.db.execute("SELECT * FROM decisions ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def unanchored(self):
        with self.lock:
            rows = self.db.execute("SELECT * FROM decisions WHERE batch_id IS NULL ORDER BY ts, rowid").fetchall()
        return [dict(r) for r in rows]

    def add_batch(self, root, leaves, txid, decision_ids):
        with self.lock:
            cur = self.db.execute("INSERT INTO batches(ts,root,leaves,txid) VALUES(?,?,?,?)",
                                  (time.time(), root, json.dumps(leaves), txid))
            bid = cur.lastrowid
            self.db.executemany("UPDATE decisions SET batch_id=? WHERE id=?", [(bid, d) for d in decision_ids])
            self.db.commit()
        return bid

    def get_batch(self, bid):
        with self.lock:
            r = self.db.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
        return dict(r) if r else None

    def batches(self, limit=20):
        with self.lock:
            rows = self.db.execute("SELECT id,ts,root,txid FROM batches ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
