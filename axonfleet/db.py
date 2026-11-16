"""The event store and its projection (SQLite, standard library only).

Everything that happens is an EVENT: appended, never changed, hash-chained per node (each event carries the hash of the node's previous
event), and stamped with a Lamport clock. The tables the apps read (users, robots, versions, ...) are a PROJECTION: replaying the events
in the total order (lamport, origin, seq) always gives the same tables, on every node. Two nodes (the local Python app and the web
host) therefore converge by exchanging the events the other lacks; a rule that a late-arriving event would break (an edit of a
version another node had already released) is recorded in `conflicts`, not applied.
"""
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from .diffing import canonical

PROJECTION = """
CREATE TABLE users(username TEXT PRIMARY KEY, salt TEXT, pw_hash TEXT, role TEXT, active INTEGER, created TEXT, authority INTEGER DEFAULT 1, title TEXT DEFAULT '');
CREATE TABLE reviews(id TEXT PRIMARY KEY, kind TEXT, subject TEXT, title TEXT, description TEXT, requested_by TEXT, created TEXT, reviewer TEXT, review_date TEXT,
                     result TEXT, reason TEXT, status TEXT, data TEXT, completed TEXT);
CREATE TABLE robots(id TEXT PRIMARY KEY, name TEXT, type TEXT, tags TEXT, notes TEXT, key_salt TEXT, key_hash TEXT, created TEXT, retired INTEGER DEFAULT 0, endpoint TEXT DEFAULT '', simulator INTEGER DEFAULT 0);
CREATE TABLE robot_keys(robot TEXT PRIMARY KEY, key_plain TEXT);
CREATE TABLE groups(name TEXT PRIMARY KEY, kind TEXT, description TEXT, created TEXT);
CREATE TABLE group_members(grp TEXT, robot TEXT, PRIMARY KEY(grp, robot));
CREATE TABLE configs(name TEXT PRIMARY KEY, robot_type TEXT, description TEXT, created TEXT);
CREATE TABLE versions(id TEXT PRIMARY KEY, config TEXT, number INTEGER, state TEXT, payload TEXT, payload_hash TEXT, parent TEXT, author TEXT,
                      notes TEXT, created TEXT, updated TEXT, decided_by TEXT, decided_at TEXT);
CREATE TABLE changes(id TEXT PRIMARY KEY, version TEXT, summary TEXT, rationale TEXT, payload TEXT, payload_hash TEXT, status TEXT, author TEXT,
                     reviewer TEXT, comment TEXT, created TEXT, decided TEXT);
CREATE TABLE deployments(n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, version TEXT, target_kind TEXT, target_name TEXT, created_by TEXT, created TEXT, note TEXT);
CREATE TABLE deployment_robots(deployment TEXT, robot TEXT, status TEXT, hash TEXT, updated TEXT, PRIMARY KEY(deployment, robot));
CREATE TABLE reports(robot TEXT PRIMARY KEY, version TEXT, hash TEXT, drift TEXT, status TEXT, ts TEXT, activity TEXT DEFAULT '{}');
CREATE TABLE alerts_ack(key TEXT PRIMARY KEY, who TEXT, ts TEXT);
CREATE TABLE test_results(id TEXT PRIMARY KEY, robot TEXT, session TEXT, test_id TEXT, name TEXT, outcome TEXT, started TEXT, duration_s REAL, dut TEXT, serial TEXT,
                          report TEXT, monitor TEXT, report_file TEXT, ts TEXT, analysis TEXT DEFAULT '{}', files TEXT DEFAULT '{}', n INTEGER);
CREATE TABLE sessions(session TEXT PRIMARY KEY, robot TEXT, n INTEGER, first TEXT);
CREATE TABLE logs(n INTEGER PRIMARY KEY AUTOINCREMENT, robot TEXT, session TEXT, ts TEXT, line TEXT);
CREATE INDEX logs_robot ON logs(robot, n);
CREATE TABLE conflicts(event_id TEXT PRIMARY KEY, reason TEXT);
"""
TABLES = ("users", "reviews", "sessions", "robots", "robot_keys", "alerts_ack", "test_results", "logs", "groups", "group_members", "configs", "versions", "changes", "deployments", "deployment_robots", "reports", "conflicts")

# legal moves of a version through its life
TRANSITIONS = {"development": ("candidate",), "candidate": ("released", "development"), "released": ("retired",), "retired": ()}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def short_id(prefix: str) -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:8])


def event_hash(ev) -> str:
    body = canonical([ev["origin"], ev["seq"], ev["lamport"], ev["ts"], ev["actor"], ev["type"], ev["payload"], ev["prev_hash"]])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str, node_id: str = None):
        self.path = path
        if path != ":memory:" and os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA journal_mode=WAL") if path != ":memory:" else None
        self.conn.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, origin TEXT, seq INTEGER, lamport INTEGER, ts TEXT, actor TEXT,
                             type TEXT, payload TEXT, prev_hash TEXT, hash TEXT, UNIQUE(origin, seq))""")
        self.conn.execute("CREATE INDEX IF NOT EXISTS ev_order ON events(lamport, origin, seq)")
        row = self.conn.execute("SELECT value FROM meta WHERE key='node_id'").fetchone()
        if row is None:
            self.conn.execute("INSERT INTO meta VALUES('node_id', ?)", (node_id or "n-" + uuid.uuid4().hex[:6],))
        elif node_id and row["value"] != node_id:
            raise ValueError("this database belongs to node %s" % row["value"])
        self.node_id = self.conn.execute("SELECT value FROM meta WHERE key='node_id'").fetchone()["value"]
        have = {r["name"] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        from . import __version__ as _v
        if any(t not in have for t in TABLES) or self.meta("projection_version") != _v:
            self.rebuild()                                   # a new database, an older version's, or new projector code: replayed from the log
            self.set_meta("projection_version", _v)

    # ------------------------------------------------------------------ meta
    def meta(self, key, default=None):
        with self.lock:
            r = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return r["value"] if r else default

    def set_meta(self, key, value):
        with self.lock:
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    # ------------------------------------------------------------------ events
    def append(self, actor: str, type_: str, payload: dict) -> dict:
        with self.lock:
            last = self.conn.execute("SELECT seq, hash FROM events WHERE origin=? ORDER BY seq DESC LIMIT 1", (self.node_id,)).fetchone()
            lam = self.conn.execute("SELECT COALESCE(MAX(lamport), 0) FROM events").fetchone()[0] + 1
            ev = {"origin": self.node_id, "seq": (last["seq"] if last else 0) + 1, "lamport": lam, "ts": now(), "actor": actor, "type": type_,
                  "payload": payload, "prev_hash": last["hash"] if last else ""}
            ev["id"] = "%s:%d" % (ev["origin"], ev["seq"])
            ev["hash"] = event_hash(ev)
            self._insert(ev)
            self.conn.execute("BEGIN")
            try:
                apply_event(self.conn, ev)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK"); raise
            return ev

    def _insert(self, ev):
        self.conn.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?)", (ev["id"], ev["origin"], ev["seq"], ev["lamport"], ev["ts"], ev["actor"], ev["type"],
                                                                             canonical(ev["payload"]), ev["prev_hash"], ev["hash"]))

    @staticmethod
    def _row(r):
        d = dict(r); d["payload"] = json.loads(d["payload"]); return d

    def heads(self) -> dict:
        with self.lock:
            return {r["origin"]: r["seq"] for r in self.conn.execute("SELECT origin, MAX(seq) AS seq FROM events GROUP BY origin")}

    def since(self, heads: dict, limit: int = 5000):
        """The events a peer that holds `heads` lacks, oldest first per origin."""
        out = []
        with self.lock:
            return self._since(heads, limit)

    def _since(self, heads, limit):
        out = []
        for origin in [r["origin"] for r in self.conn.execute("SELECT DISTINCT origin FROM events")]:
            for r in self.conn.execute("SELECT * FROM events WHERE origin=? AND seq>? ORDER BY seq LIMIT ?", (origin, int(heads.get(origin, 0)), limit)):
                out.append(self._row(r))
        return out

    def ingest(self, events) -> dict:
        """Take events from a peer: verify each hash and its place in its origin's chain, store the new ones, replay. Returns counts."""
        new = bad = dup = 0
        with self.lock:
            by_origin = {}
            for ev in events:
                by_origin.setdefault(ev.get("origin"), []).append(ev)
            for origin, evs in by_origin.items():
                evs.sort(key=lambda e: e.get("seq", 0))
                if origin == self.node_id:
                    dup += len(evs); continue                        # our own events come back from a peer: nothing to do
                last = self.conn.execute("SELECT seq, hash FROM events WHERE origin=? ORDER BY seq DESC LIMIT 1", (origin,)).fetchone()
                seq, prev = (last["seq"], last["hash"]) if last else (0, "")
                for ev in evs:
                    try:
                        ok = (ev["id"] == "%s:%d" % (ev["origin"], ev["seq"]) and event_hash(ev) == ev["hash"])
                    except (KeyError, TypeError):
                        ok = False
                    if not ok:
                        bad += 1; break
                    if ev["seq"] <= seq:
                        dup += 1; continue
                    if ev["seq"] != seq + 1 or ev["prev_hash"] != prev:
                        bad += 1; break                              # a gap or a broken chain: take nothing further from this origin
                    self._insert(ev); seq, prev = ev["seq"], ev["hash"]; new += 1
            if new:
                self.rebuild()
        return {"new": new, "rejected": bad, "duplicate": dup}

    def verify_chain(self):
        """Problems found re-reading the whole log (empty list when sound)."""
        problems, last = [], {}
        with self.lock:
            rows = self.conn.execute("SELECT * FROM events ORDER BY origin, seq").fetchall()
        for r in rows:
            ev = self._row(r)
            if event_hash(ev) != ev["hash"]:
                problems.append("%s: hash does not match" % ev["id"])
            prev_seq, prev_hash = last.get(ev["origin"], (0, ""))
            if ev["seq"] != prev_seq + 1 or ev["prev_hash"] != prev_hash:
                problems.append("%s: not in sequence" % ev["id"])
            last[ev["origin"]] = (ev["seq"], ev["hash"])
        return problems

    def events(self, limit=200, actor=None, type_prefix=None, before_lamport=None):
        q, args = "SELECT * FROM events WHERE 1=1", []
        if actor:
            q += " AND actor=?"; args.append(actor)
        if type_prefix:
            q += " AND type LIKE ?"; args.append(type_prefix + "%")
        if before_lamport:
            q += " AND lamport<?"; args.append(int(before_lamport))
        q += " ORDER BY lamport DESC, origin DESC, seq DESC LIMIT ?"; args.append(int(limit))
        with self.lock:
            return [self._row(r) for r in self.conn.execute(q, args)]

    # ------------------------------------------------------------------ projection
    def rebuild(self):
        """Throw the tables away and replay every event in the total order."""
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                for t in TABLES:
                    self.conn.execute("DROP TABLE IF EXISTS %s" % t)
                for stmt in PROJECTION.strip().split(";\n"):
                    if stmt.strip():
                        self.conn.execute(stmt)
                for r in self.conn.execute("SELECT * FROM events ORDER BY lamport, origin, seq").fetchall():
                    apply_event(self.conn, self._row(r))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK"); raise

    def q(self, sql, args=()):
        with self.lock:                                      # one connection shared by the server's threads: every use takes the lock
            return [dict(r) for r in self.conn.execute(sql, args)]

    def one(self, sql, args=()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None


# ---------------------------------------------------------------------- the projector
def _session(conn, session, robot, ts):
    """L-001, L-002 ... : a session gets its number the first time the fleet hears of it."""
    if conn.execute("SELECT 1 FROM sessions WHERE session=?", (session,)).fetchone() is None:
        n = conn.execute("SELECT COALESCE(MAX(n), 0) + 1 AS n FROM sessions").fetchone()["n"]
        conn.execute("INSERT INTO sessions VALUES(?,?,?,?)", (session, robot, n, ts))


def _conflict(conn, ev, why):
    conn.execute("INSERT OR REPLACE INTO conflicts VALUES(?,?)", (ev["id"], why))


def apply_event(conn, ev):
    """Apply one event to the projection. Deterministic; a rule the event would break is recorded as a conflict instead."""
    p, t, ts = ev["payload"], ev["type"], ev["ts"]
    ex = lambda sql, *a: conn.execute(sql, a)
    one = lambda sql, *a: conn.execute(sql, a).fetchone()
    if t == "user.created":
        if one("SELECT 1 FROM users WHERE username=?", p["username"]):
            return _conflict(conn, ev, "user %s already exists" % p["username"])
        ex("INSERT INTO users VALUES(?,?,?,?,1,?,?,?)", p["username"], p["salt"], p["pw_hash"], p["role"], ts, int(p.get("authority", {"view_only": 1, "view": 1, "limited_edit": 2, "manager": 3, "admin": 4}.get(p["role"], 1))), p.get("title", ""))
    elif t == "user.authority_changed":
        ex("UPDATE users SET authority=?, title=COALESCE(?, title) WHERE username=?", int(p["authority"]), p.get("title"), p["username"])
    elif t == "user.role_changed":
        ex("UPDATE users SET role=? WHERE username=?", p["role"], p["username"])
    elif t == "user.active_changed":
        ex("UPDATE users SET active=? WHERE username=?", 1 if p["active"] else 0, p["username"])
    elif t == "user.password_changed":
        ex("UPDATE users SET salt=?, pw_hash=? WHERE username=?", p["salt"], p["pw_hash"], p["username"])
    elif t == "robot.registered":
        if one("SELECT 1 FROM robots WHERE id=?", p["id"]):
            return _conflict(conn, ev, "robot %s already exists" % p["id"])
        ex("INSERT INTO robots VALUES(?,?,?,?,?,?,?,?,0,?,?)", p["id"], p.get("name", p["id"]), p["type"], json.dumps(p.get("tags", [])), p.get("notes", ""),
           p.get("key_salt", ""), p.get("key_hash", ""), ts, p.get("endpoint", ""), 1 if p.get("simulator") else 0)
        if p.get("key_plain"):                                   # a robot imported by scan: the fleet keeps the key to push to it (it never shows it)
            ex("INSERT OR REPLACE INTO robot_keys VALUES(?,?)", p["id"], p["key_plain"])
    elif t == "robot.updated":
        for k in ("name", "notes", "endpoint", "type"):
            if k in p:
                ex("UPDATE robots SET %s=? WHERE id=?" % k, p[k], p["id"])
        if "tags" in p:
            ex("UPDATE robots SET tags=? WHERE id=?", json.dumps(p["tags"]), p["id"])
        if "retired" in p:
            ex("UPDATE robots SET retired=? WHERE id=?", 1 if p["retired"] else 0, p["id"])
    elif t == "group.created":
        if one("SELECT 1 FROM groups WHERE name=?", p["name"]):
            return _conflict(conn, ev, "group %s already exists" % p["name"])
        ex("INSERT INTO groups VALUES(?,?,?,?)", p["name"], {"lab": "development", "canary": "testing"}.get(p["kind"], p["kind"]), p.get("description", ""), ts)   # "lab" was renamed
    elif t == "group.updated":
        if "description" in p:
            ex("UPDATE groups SET description=? WHERE name=?", p["description"], p["name"])
        if "kind" in p:
            ex("UPDATE groups SET kind=? WHERE name=?", {"lab": "development", "canary": "testing"}.get(p["kind"], p["kind"]), p["name"])
    elif t == "group.renamed":
        if one("SELECT 1 FROM groups WHERE name=?", p["to"]):
            return _conflict(conn, ev, "group %s already exists" % p["to"])
        ex("UPDATE groups SET name=? WHERE name=?", p["to"], p["from"])
        ex("UPDATE group_members SET grp=? WHERE grp=?", p["to"], p["from"])
        ex("UPDATE deployments SET target_name=? WHERE target_kind='group' AND target_name=?", p["to"], p["from"])
    elif t == "group.member_added":
        ex("DELETE FROM group_members WHERE robot=?", p["robot"])                                  # one group per robot
        ex("INSERT OR IGNORE INTO group_members VALUES(?,?)", p["group"], p["robot"])
    elif t == "review.created":
        ex("INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL,NULL,'pending',?,NULL)", p["id"], p["kind"], p.get("subject", ""), p.get("title", ""),
           p.get("description", ""), ev["actor"], ts, json.dumps(p.get("data", {})))
    elif t == "review.completed":
        r = one("SELECT * FROM reviews WHERE id=?", p["id"])
        if r is None or r["status"] != "pending":
            return _conflict(conn, ev, "review is not pending")
        ex("UPDATE reviews SET reviewer=?, review_date=?, title=?, description=?, result=?, reason=?, status='complete', completed=? WHERE id=?",
           ev["actor"], p.get("review_date", ts[:10]), p.get("title", r["title"]), p.get("description", r["description"]), p["result"], p.get("reason", ""), ts, p["id"])
        d = json.loads(r["data"] or "{}")
        if p["result"] == "PASS" and r["kind"] == "robot_move":
            for rb in d.get("robots") or [d.get("robot")]:
                ex("DELETE FROM group_members WHERE robot=?", rb); ex("INSERT OR IGNORE INTO group_members VALUES(?,?)", d["to"], rb)
        if r["kind"] == "config_change":
            c = one("SELECT * FROM changes WHERE id=?", r["subject"])
            if c is not None and c["status"] == "open":
                if p["result"] == "PASS":
                    v = one("SELECT state FROM versions WHERE id=?", c["version"])
                    if v is not None and v["state"] == "candidate":
                        ex("UPDATE versions SET payload=?, payload_hash=?, updated=? WHERE id=?", c["payload"], c["payload_hash"], ts, c["version"])
                ex("UPDATE changes SET status=?, reviewer=?, comment=?, decided=? WHERE id=?", "approved" if p["result"] == "PASS" else "rejected", ev["actor"], p.get("reason", ""), ts, r["subject"])
    elif t == "review.deleted":
        ex("DELETE FROM reviews WHERE id=?", p["id"])
    elif t == "group.member_removed":
        ex("DELETE FROM group_members WHERE grp=? AND robot=?", p["group"], p["robot"])
    elif t == "config.created":
        if one("SELECT 1 FROM configs WHERE name=?", p["name"]):
            return _conflict(conn, ev, "configuration %s already exists" % p["name"])
        ex("INSERT INTO configs VALUES(?,?,?,?)", p["name"], p["robot_type"], p.get("description", ""), ts)
    elif t == "version.created":
        n = one("SELECT COALESCE(MAX(number), 0) + 1 AS n FROM versions WHERE config=?", p["config"])["n"]      # numbered by the total order: stable on every node
        ex("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)", p["id"], p["config"], n, "development", json.dumps(p["payload"], sort_keys=True),
           p["hash"], p.get("parent"), ev["actor"], p.get("notes", ""), ts, ts)
    elif t == "version.edited":
        v = one("SELECT state FROM versions WHERE id=?", p["id"])
        if v is None:
            return _conflict(conn, ev, "no such version")
        if v["state"] in ("released", "retired"):
            return _conflict(conn, ev, "edit refused: the version is %s (read-only)" % v["state"])
        ex("UPDATE versions SET payload=?, payload_hash=?, notes=COALESCE(?, notes), updated=? WHERE id=?",
           json.dumps(p["payload"], sort_keys=True), p["hash"], p.get("notes"), ts, p["id"])
    elif t == "version.state_changed":
        v = one("SELECT state FROM versions WHERE id=?", p["id"])
        if v is None or p["to"] not in TRANSITIONS.get(v["state"], ()):
            return _conflict(conn, ev, "transition %s -> %s refused" % (v["state"] if v else "?", p["to"]))
        ex("UPDATE versions SET state=?, updated=?, decided_by=?, decided_at=? WHERE id=?", p["to"], ts, ev["actor"], ts, p["id"])
    elif t == "change.requested":
        ex("INSERT OR IGNORE INTO changes VALUES(?,?,?,?,?,?,?,?,NULL,NULL,?,NULL)", p["id"], p["version"], p["summary"], p["rationale"],
           json.dumps(p["payload"], sort_keys=True), p["hash"], "open", ev["actor"], ts)
        ex("INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL,NULL,'pending',?,NULL)", "R-" + p["id"], "config_change", p["id"], p["summary"], p["rationale"],
           ev["actor"], ts, json.dumps({"version": p["version"]}))
    elif t == "change.reviewed":
        c = one("SELECT * FROM changes WHERE id=?", p["id"])
        if c is None or c["status"] != "open":
            return _conflict(conn, ev, "change is not open")
        status = "approved" if p["decision"] == "approve" else "rejected"
        if status == "approved":
            v = one("SELECT state FROM versions WHERE id=?", c["version"])
            if v is None or v["state"] != "candidate":
                return _conflict(conn, ev, "approval refused: the version is no longer a candidate")
            ex("UPDATE versions SET payload=?, payload_hash=?, updated=? WHERE id=?", c["payload"], c["payload_hash"], ts, c["version"])
        ex("UPDATE changes SET status=?, reviewer=?, comment=?, decided=? WHERE id=?", status, ev["actor"], p.get("comment", ""), ts, p["id"])
        ex("UPDATE reviews SET reviewer=?, review_date=?, result=?, reason=?, status='complete', completed=? WHERE id=? AND status='pending'", ev["actor"], ts[:10],
           "PASS" if status == "approved" else "FAIL", p.get("comment", "") or ("review accepted" if status == "approved" else ""), ts, "R-" + p["id"])
    elif t == "deployment.created":
        ex("INSERT OR IGNORE INTO deployments(id, version, target_kind, target_name, created_by, created, note) VALUES(?,?,?,?,?,?,?)", p["id"], p["version"],
           p["target_kind"], p["target_name"], ev["actor"], ts, p.get("note", ""))
        for r in p["robots"]:
            ex("INSERT OR IGNORE INTO deployment_robots VALUES(?,?,?,NULL,?)", p["id"], r, "pending", ts)
    elif t == "deployment.robot_status":
        ex("UPDATE deployment_robots SET status=?, hash=?, updated=? WHERE deployment=? AND robot=?", p["status"], p.get("hash"), ts, p["deployment"], p["robot"])
    elif t == "robot.reported":
        ex("INSERT OR REPLACE INTO reports VALUES(?,?,?,?,?,?,?)", p["robot"], p.get("version"), p.get("hash"), json.dumps(p.get("drift", [])), p.get("status", "ok"), ts,
           json.dumps(p.get("activity", {})))
    elif t == "robot.test_result":
        r = p["report"]
        n = one("SELECT COALESCE(MAX(n), 0) + 1 AS n FROM test_results")["n"]                            # T-001, T-002 ... in the order the fleet received them
        ex("INSERT OR REPLACE INTO test_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", p["id"], p["robot"], p.get("session", ""), r.get("test_id", ""), r.get("name", ""),
           r.get("outcome", ""), r.get("started", ""), r.get("duration_s"), (r.get("dut") or {}).get("name", ""), (r.get("dut") or {}).get("serial", ""),
           json.dumps(r), json.dumps(p.get("monitor", {})), p.get("report_file", ""), ts, json.dumps(p.get("analysis", {})), json.dumps(p.get("files", {})), n)
        if p.get("session"):
            _session(conn, p["session"], p["robot"], ts)
    elif t == "robot.log":
        if p.get("session"):
            _session(conn, p["session"], p["robot"], ts)
        for ln in p.get("lines", []):
            ex("INSERT INTO logs(robot, session, ts, line) VALUES(?,?,?,?)", p["robot"], p.get("session", ""), ts, ln)
    elif t == "alert.acknowledged":
        ex("INSERT OR REPLACE INTO alerts_ack VALUES(?,?,?)", p["key"], ev["actor"], ts)
