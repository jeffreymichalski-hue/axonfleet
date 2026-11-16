"""The fleet service: every operation, with its permission and lifecycle rules. The web server, the desktop app and the command line
all call this and nothing else, so the rules are the same wherever a request comes from.

Lifecycle of a configuration version
  development   edited freely by limited_edit and above; documentation and review are available but optional
  candidate     changed only through a change request: documented (summary + rationale), reviewed and approved by a manager who is not
                its author; deployable to testing and development groups only
  released      read-only for good; to change it, fork a new development version; deployable anywhere
  retired       read-only, not deployable
"""
import json
import re
import secrets
import time
from collections import namedtuple

from . import auth
from .db import Store, TRANSITIONS, short_id
from .diffing import diff as _diff, payload_hash

User = namedtuple("User", "username role")
GROUP_KINDS = ("development", "testing", "production", "other")
KIND_ALIASES = {"lab": "development", "canary": "testing"}
MAX_PAYLOAD = 2_000_000
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")


class FleetError(Exception):
    code = 400


class Denied(FleetError):
    code = 403


class NotFound(FleetError):
    code = 404


class Conflict(FleetError):
    code = 409


class Locked(FleetError):
    code = 429


class Fleet:
    def __init__(self, path=":memory:", node_id=None):
        self.store = Store(path, node_id)
        self._fails = {}
        self.scan_port = 8471
        self._last_scan = {}

    # ------------------------------------------------------------------ helpers
    @property
    def node_id(self):
        return self.store.node_id

    def _need(self, user: User, action: str):
        if user is None or not auth.can(user.role, action):
            raise Denied("%s may not do that (%s needs %s)" % (user.username if user else "nobody", action, auth.LABELS[auth.PERMISSIONS[action]]))

    @staticmethod
    def _name(s, what):
        if not isinstance(s, str) or not NAME_RE.match(s):
            raise FleetError("%s must be 1-48 letters, digits, '_', '-' or '.', starting with a letter or digit" % what)
        return s

    @staticmethod
    def _text(s, minimum, what):
        s = (s or "").strip()
        if len(s) < minimum:
            raise FleetError("%s is required (at least %d characters): changes to a candidate are documented" % (what, minimum))
        return s

    @staticmethod
    def _payload(p):
        if not isinstance(p, dict):
            raise FleetError("a configuration payload is a JSON object")
        if len(json.dumps(p)) > MAX_PAYLOAD:
            raise FleetError("the payload is larger than %d bytes" % MAX_PAYLOAD)
        return p

    def _emit(self, user, type_, payload):
        return self.store.append(user.username if isinstance(user, User) else str(user), type_, payload)

    # ------------------------------------------------------------------ users and login
    def has_users(self):
        return self.store.one("SELECT COUNT(*) AS n FROM users")["n"] > 0

    def bootstrap_admin(self, username, password):
        if self.has_users():
            raise Conflict("the first administrator already exists")
        self._name(username, "a user name")
        bad = auth.check_password_rules(password, username)
        if bad:
            raise FleetError(bad)
        salt, h = auth.hash_password(password)
        self._emit("system", "user.created", {"username": username, "salt": salt, "pw_hash": h, "role": "admin"})
        return User(username, "admin")

    def default_login_in_use(self):
        """True while the first administrator still signs in as admin / admin."""
        u = self.store.one("SELECT * FROM users WHERE username=? AND active=1", (auth.FIRST_LOGIN[0],))
        return bool(u and auth.verify_password(auth.FIRST_LOGIN[1], u["salt"], u["pw_hash"]))

    def login(self, username, password) -> User:
        fails, until = self._fails.get(username, (0, 0))
        if until > time.time():
            raise Locked("too many failed attempts for %s; try again in %d s" % (username, until - time.time()))
        u = self.store.one("SELECT * FROM users WHERE username=?", (username,))
        ok = u is not None and u["active"] and auth.verify_password(password or "", u["salt"], u["pw_hash"])
        if u is None:
            auth.hash_password(password or "")                       # the same work whether or not the name exists
        if not ok:
            fails += 1
            self._fails[username] = (fails, time.time() + 60 if fails >= 5 else 0)
            raise Denied("wrong user name or password")
        self._fails.pop(username, None)
        return User(u["username"], u["role"])

    def user(self, username):
        u = self.store.one("SELECT username, role, active FROM users WHERE username=?", (username,))
        return User(u["username"], u["role"]) if u and u["active"] else None

    def users(self, actor):
        self._need(actor, "users.manage")
        return self.store.q("SELECT username, role, active, created FROM users ORDER BY username")

    def warnings_for_admin(self):
        return ["the administrator still signs in as admin / admin: change it on the Users page"] if self.default_login_in_use() else []

    def create_user(self, actor, username, password, role, authority=None, title=""):
        self._need(actor, "users.manage")
        self._name(username, "a user name")
        if role not in auth.ROLES:
            raise FleetError("role must be one of %s" % ", ".join(auth.ROLES))
        bad = auth.check_password_rules(password)
        if bad:
            raise FleetError(bad)
        if self.store.one("SELECT 1 FROM users WHERE username=?", (username,)):
            raise Conflict("user %s exists" % username)
        salt, h = auth.hash_password(password)
        ev = {"username": username, "salt": salt, "pw_hash": h, "role": role, "title": title}
        if authority is not None:
            ev["authority"] = int(authority)
        self._emit(actor, "user.created", ev)

    def set_role(self, actor, username, role):
        self._need(actor, "users.manage")
        if role not in auth.ROLES:
            raise FleetError("role must be one of %s" % ", ".join(auth.ROLES))
        self._admin_guard(username, role=role)
        self._emit(actor, "user.role_changed", {"username": username, "role": role})

    def set_active(self, actor, username, active):
        self._need(actor, "users.manage")
        self._admin_guard(username, active=active)
        self._emit(actor, "user.active_changed", {"username": username, "active": bool(active)})

    def _admin_guard(self, username, role=None, active=None):
        u = self.store.one("SELECT * FROM users WHERE username=?", (username,))
        if u is None:
            raise NotFound("no user %s" % username)
        loses = u["role"] == "admin" and u["active"] and ((role and role != "admin") or active is False)
        if loses and self.store.one("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND active=1")["n"] <= 1:
            raise Conflict("the last administrator cannot be demoted or disabled")

    def change_password(self, actor, username, new_password):
        if actor.username != username:
            self._need(actor, "users.manage")
        bad = auth.check_password_rules(new_password)
        if bad:
            raise FleetError(bad)
        salt, h = auth.hash_password(new_password)
        self._emit(actor, "user.password_changed", {"username": username, "salt": salt, "pw_hash": h})

    # ------------------------------------------------------------------ robots and groups
    def register_robot(self, actor, robot_id, robot_type, name=None, tags=(), notes="", endpoint="", simulator=False):
        """Returns the robot's key. Registered by hand it is shown once for the agent; imported by scan (endpoint given) the fleet keeps it
        and hands it to the robot itself, so nobody sees it."""
        self._need(actor, "robots.manage")
        self._name(robot_id, "a robot id"); self._name(robot_type, "a robot type")
        if self.store.one("SELECT 1 FROM robots WHERE id=?", (robot_id,)):
            raise Conflict("robot %s exists" % robot_id)
        key = secrets.token_urlsafe(24)
        salt, h = auth.hash_password(key)
        ev = {"id": robot_id, "type": robot_type, "name": name or robot_id, "tags": sorted(set(tags)), "notes": notes, "key_salt": salt, "key_hash": h,
              "endpoint": endpoint, "simulator": bool(simulator)}
        if endpoint:
            ev["key_plain"] = key
        self._emit(actor, "robot.registered", ev)
        return key

    def update_robot(self, actor, robot_id, **fields):
        self._need(actor, "robots.manage")
        if not self.store.one("SELECT 1 FROM robots WHERE id=?", (robot_id,)):
            raise NotFound("no robot %s" % robot_id)
        allowed = {k: v for k, v in fields.items() if k in ("name", "notes", "tags", "retired", "endpoint")}
        self._emit(actor, "robot.updated", dict(allowed, id=robot_id))

    def create_group(self, actor, name, kind="other", description=""):
        self._need(actor, "groups.manage")
        self._name(name, "a group name")
        kind = KIND_ALIASES.get(kind, kind)
        if kind not in GROUP_KINDS:
            raise FleetError("a group is one of: %s" % ", ".join(GROUP_KINDS))
        if self.store.one("SELECT 1 FROM groups WHERE name=?", (name,)):
            raise Conflict("group %s exists" % name)
        self._emit(actor, "group.created", {"name": name, "kind": kind, "description": description})

    def update_group(self, actor, name, description=None, kind=None):
        self._need(actor, "groups.manage")
        if not self.store.one("SELECT 1 FROM groups WHERE name=?", (name,)):
            raise NotFound("no group %s" % name)
        p = {"name": name}
        if description is not None:
            p["description"] = str(description)[:200]
        if kind is not None:
            kind = KIND_ALIASES.get(kind, kind)
            if kind not in GROUP_KINDS:
                raise FleetError("a group is one of: %s" % ", ".join(GROUP_KINDS))
            p["kind"] = kind
        self._emit(actor, "group.updated", p)

    def rename_group(self, actor, old, new):
        self._need(actor, "groups.manage")
        self._name(new, "a group name")
        if not self.store.one("SELECT 1 FROM groups WHERE name=?", (old,)):
            raise NotFound("no group %s" % old)
        if self.store.one("SELECT 1 FROM groups WHERE name=?", (new,)):
            raise Conflict("group %s exists" % new)
        self._emit(actor, "group.renamed", {"from": old, "to": new})

    LADDER = ("development", "testing", "production")
    AUTHORITY = {1: "view only", 2: "view, change", 3: "view, design approve", 4: "view, release approve"}

    def add_member(self, actor, group, robot, title="", description=""):
        """Put a robot in a group (it leaves its current one). A forward step on the ladder development -> testing -> production opens a
        review and waits for it; a step back applies at once; development -> production directly is refused. Returns a review id or None."""
        self._need(actor, "groups.manage")
        g = self.store.one("SELECT * FROM groups WHERE name=?", (group,))
        if g is None:
            raise NotFound("no group %s" % group)
        if not self.store.one("SELECT 1 FROM robots WHERE id=?", (robot,)):
            raise NotFound("no robot %s" % robot)
        cur = self.store.one("SELECT g.name, g.kind FROM groups g JOIN group_members m ON m.grp=g.name WHERE m.robot=?", (robot,))
        if cur and cur["name"] == group:
            return None
        frm, to = (cur["kind"] if cur else None), g["kind"]
        if frm in self.LADDER and to in self.LADDER and self.LADDER.index(to) > self.LADDER.index(frm):
            if self.LADDER.index(to) - self.LADDER.index(frm) > 1:
                raise Conflict("%s cannot go from %s straight to %s: it goes through testing first" % (robot, frm, to))
            if self.store.one("SELECT 1 FROM reviews WHERE kind='robot_move' AND subject=? AND status='pending'", (robot,)):
                raise Conflict("%s already has a move waiting for review" % robot)
            rid = short_id("R")
            self._emit(actor, "review.created", {"id": rid, "kind": "robot_move", "subject": robot, "title": title or "Move %s to %s (%s)" % (robot, group, to),
                                                 "description": description or "Requested from the Groups page; robot currently in %s (%s)." % (cur["name"], frm),
                                                 "data": {"robot": robot, "from": cur["name"], "from_kind": frm, "to": group, "to_kind": to}})
            return rid
        self._emit(actor, "group.member_added", {"group": group, "robot": robot})
        return None

    # ------------------------------------------------------------------ reviews
    def reviews(self, actor, status=None):
        self._need(actor, "changes.view")
        rows = self.store.q("SELECT * FROM reviews" + (" WHERE status=?" if status else "") + " ORDER BY created DESC", (status,) if status else ())
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
            r["needs"] = self._review_authority(r)
        return rows

    def review(self, actor, rid):
        self._need(actor, "changes.view")
        r = self.store.one("SELECT * FROM reviews WHERE id=?", (rid,))
        if r is None:
            raise NotFound("no review %s" % rid)
        r["data"] = json.loads(r["data"] or "{}"); r["needs"] = self._review_authority(r)
        if r["kind"] == "config_change":
            c = self.store.one("SELECT * FROM changes WHERE id=?", (r["subject"],))
            if c:
                v = self._version_row(c["version"]); r["change"] = {"version_label": "%s v%d" % (v["config"], v["number"]), "state": v["state"],
                                                                     "diff": _diff(json.loads(v["payload"]), json.loads(c["payload"]))}
        return r

    @staticmethod
    def _review_authority(r):
        d = r["data"] if isinstance(r["data"], dict) else json.loads(r["data"] or "{}")
        if r["kind"] == "robot_move":
            return 4 if d.get("to_kind") == "production" else 3
        return 3

    def request_move(self, actor, robots, group, description=""):
        """One review for moving one or several robots into a group up the ladder (testing or production). Robots that would only step
        back or sideways are refused here: those moves are made on the Groups page and apply at once."""
        self._need(actor, "groups.manage")
        g = self.store.one("SELECT * FROM groups WHERE name=?", (group,))
        if g is None:
            raise NotFound("no group %s" % group)
        if g["kind"] not in ("testing", "production"):
            raise FleetError("a review moves robots into a testing or production group; %s is a %s group" % (group, g["kind"]))
        robots = [r for r in (robots or []) if r]
        if not robots:
            raise FleetError("choose at least one robot")
        froms = {}
        for rb in robots:
            if not self.store.one("SELECT 1 FROM robots WHERE id=?", (rb,)):
                raise NotFound("no robot %s" % rb)
            cur = self.store.one("SELECT g.name, g.kind FROM groups g JOIN group_members m ON m.grp=g.name WHERE m.robot=?", (rb,))
            want = self.LADDER.index(g["kind"])
            have = self.LADDER.index(cur["kind"]) if cur and cur["kind"] in self.LADDER else -1
            if cur and cur["name"] == group:
                raise Conflict("%s is already in %s" % (rb, group))
            if have < 0 or want - have != 1:
                raise Conflict("%s is in %s (%s): only the next step up needs a review (%s)" % (rb, cur["name"] if cur else "no group", cur["kind"] if cur else "-",
                               "development -> testing, testing -> production"))
            if self.store.one("SELECT 1 FROM reviews WHERE kind='robot_move' AND status='pending' AND (subject=? OR data LIKE ?)", (rb, '%"' + rb + '"%')):
                raise Conflict("%s already has a move waiting for review" % rb)
            froms[rb] = cur["name"]
        rid = short_id("R")
        title = "Move %s to %s (%s)" % (", ".join(robots), group, g["kind"])
        self._emit(actor, "review.created", {"id": rid, "kind": "robot_move", "subject": ", ".join(robots), "title": title,
                                             "description": description or "Requested on the Review page.",
                                             "data": {"robots": robots, "robot": robots[0], "froms": froms, "from": froms[robots[0]], "from_kind": self.LADDER[want - 1], "to": group, "to_kind": g["kind"]}})
        return rid

    def complete_review(self, actor, rid, title, description, result, reason="", approved=False, review_date=None):
        """The reviewer fills every field and ticks approved; otherwise the review stays pending and the error says what is missing."""
        self._need(actor, "changes.view")
        r = self.store.one("SELECT * FROM reviews WHERE id=?", (rid,))
        if r is None:
            raise NotFound("no review %s" % rid)
        if r["status"] != "pending":
            raise Conflict("review %s is already complete" % rid)
        if r["requested_by"] == actor.username and actor.role != "admin":
            raise Denied("a review is done by someone other than the person who requested it (an admin may, for testing)")
        u = self.store.one("SELECT authority FROM users WHERE username=?", (actor.username,))
        need = self._review_authority(r)
        if actor.role == "admin":
            need = 1                                                   # an admin reviews anything, including their own requests, so the application can be tested quickly
        if (u["authority"] if u else 1) < need:
            raise Denied("this review needs authority %d (%s); %s has %d" % (need, self.AUTHORITY[need], actor.username, u["authority"] if u else 1))
        missing = []
        if not (title or "").strip(): missing.append("title")
        if not (description or "").strip(): missing.append("description")
        if result not in ("PASS", "FAIL"): missing.append("result (PASS or FAIL)")
        reason = (reason or "").strip()
        if result == "PASS" and not reason:
            reason = "review accepted"
        if result == "FAIL" and not reason: missing.append("reason (required for FAIL)")
        if not approved: missing.append("the approved check")
        if missing:
            raise FleetError("the review stays pending; still needed: " + ", ".join(missing))
        if r["kind"] == "config_change" and result == "PASS":
            c = self.store.one("SELECT * FROM changes WHERE id=?", (r["subject"],))
            if c is None or self._version_row(c["version"])["state"] != "candidate":
                raise Conflict("the version is no longer a candidate")
        self._emit(actor, "review.completed", {"id": rid, "title": title.strip(), "description": description.strip(), "result": result, "reason": reason,
                                               "review_date": review_date or time.strftime("%Y-%m-%d")})

    def delete_review(self, actor, rid):
        self._need(actor, "changes.review")
        if not self.store.one("SELECT 1 FROM reviews WHERE id=?", (rid,)):
            raise NotFound("no review %s" % rid)
        self._emit(actor, "review.deleted", {"id": rid})

    def review_counts(self):
        out = {"PASS": 0, "FAIL": 0, "pending": 0}
        for r in self.store.q("SELECT status, result, COUNT(*) AS n FROM reviews GROUP BY status, result"):
            out["pending" if r["status"] == "pending" else r["result"]] = out.get("pending" if r["status"] == "pending" else r["result"], 0) + r["n"]
        return out

    def reviewers(self, actor):
        self._need(actor, "changes.view")
        return [dict(u, authority_label=self.AUTHORITY.get(u["authority"], "")) for u in self.store.q("SELECT username, role, authority, title, active FROM users ORDER BY authority DESC, username")]

    def set_authority(self, actor, username, authority, title=None):
        self._need(actor, "users.manage")
        if int(authority) not in self.AUTHORITY:
            raise FleetError("authority is 1 to 4")
        if not self.store.one("SELECT 1 FROM users WHERE username=?", (username,)):
            raise NotFound("no user %s" % username)
        self._emit(actor, "user.authority_changed", {"username": username, "authority": int(authority), "title": title})

    def remove_member(self, actor, group, robot):
        self._need(actor, "groups.manage")
        self._emit(actor, "group.member_removed", {"group": group, "robot": robot})

    def groups(self, actor):
        self._need(actor, "groups.view")
        out = self.store.q("SELECT * FROM groups ORDER BY name")
        for g in out:
            g["members"] = [r["robot"] for r in self.store.q("SELECT robot FROM group_members WHERE grp=? ORDER BY robot", (g["name"],))]
        return out

    def robots(self, actor):
        self._need(actor, "robots.view")
        out = []
        for r in self.store.q("SELECT id, name, type, tags, notes, created, retired, endpoint, simulator FROM robots ORDER BY id"):
            r["tags"] = json.loads(r["tags"])
            r["groups"] = [x["grp"] for x in self.store.q("SELECT grp FROM group_members WHERE robot=? ORDER BY grp", (r["id"],))]
            r.update(self.robot_state(r["id"]))
            out.append(r)
        return out

    def robot_state(self, robot_id):
        """What the robot should run, what it says it runs, and how they compare: unassigned | no_report | in_sync | update_pending | drift."""
        a = self.store.one("""SELECT d.id AS deployment, d.version, dr.status, v.number, v.config, v.state, v.payload_hash FROM deployment_robots dr
                              JOIN deployments d ON d.id=dr.deployment JOIN versions v ON v.id=d.version WHERE dr.robot=? ORDER BY d.n DESC LIMIT 1""", (robot_id,))
        rep = self.store.one("SELECT * FROM reports WHERE robot=?", (robot_id,))
        out = {"assigned": None, "reported": None, "sync": "unassigned", "drift": []}
        if a:
            out["assigned"] = {"version": a["version"], "label": "%s v%d" % (a["config"], a["number"]), "state": a["state"], "deployment": a["deployment"], "status": a["status"]}
        if rep:
            v = self.store.one("SELECT config, number FROM versions WHERE id=?", (rep["version"],)) if rep["version"] else None
            out["reported"] = {"version": rep["version"], "label": "%s v%d" % (v["config"], v["number"]) if v else (rep["version"] or "?"), "ts": rep["ts"], "status": rep["status"]}
            out["drift"] = json.loads(rep["drift"] or "[]")
            out["activity"] = json.loads(rep["activity"] or "{}")
            out["age_s"] = self._age(rep["ts"])
        if a:
            if not rep:
                out["sync"] = "no_report"
            elif out["drift"]:
                out["sync"] = "drift"
            elif rep["hash"] == a["payload_hash"]:
                out["sync"] = "in_sync"
            else:
                out["sync"] = "update_pending"
        return out

    # ------------------------------------------------------------------ configurations and versions
    def create_config(self, actor, name, robot_type, description=""):
        self._need(actor, "versions.create")
        self._name(name, "a configuration name"); self._name(robot_type, "a robot type")
        if self.store.one("SELECT 1 FROM configs WHERE name=?", (name,)):
            raise Conflict("configuration %s exists" % name)
        self._emit(actor, "config.created", {"name": name, "robot_type": robot_type, "description": description})

    def configs(self, actor):
        self._need(actor, "versions.list")
        out = self.store.q("SELECT * FROM configs ORDER BY name")
        for c in out:
            c["versions"] = self.store.q("SELECT id, number, state FROM versions WHERE config=? ORDER BY number", (c["name"],))
        return out

    def create_version(self, actor, config, payload, notes="", parent=None):
        self._need(actor, "versions.create")
        if not self.store.one("SELECT 1 FROM configs WHERE name=?", (config,)):
            raise NotFound("no configuration %s" % config)
        self._payload(payload)
        vid = short_id("v")
        self._emit(actor, "version.created", {"id": vid, "config": config, "payload": payload, "hash": payload_hash(payload), "notes": notes, "parent": parent})
        return vid

    def fork_version(self, actor, vid, notes=""):
        """A new development version from any version: the way to change a released one."""
        v = self._version_row(vid)
        self._need(actor, "versions.create")
        return self.create_version(actor, v["config"], json.loads(v["payload"]), notes or "forked from %s v%d" % (v["config"], v["number"]), parent=vid)

    def _version_row(self, vid):
        v = self.store.one("SELECT * FROM versions WHERE id=?", (vid,))
        if v is None:
            raise NotFound("no version %s" % vid)
        return v

    def edit_version(self, actor, vid, payload, notes=None):
        v = self._version_row(vid)
        self._need(actor, "versions.edit_dev")
        if v["state"] != "development":
            raise Conflict({"candidate": "a candidate changes only through a change request (documented, reviewed and approved)",
                            "released": "a released version is read-only: fork a new development version to change it",
                            "retired": "a retired version is read-only"}[v["state"]])
        self._payload(payload)
        self._emit(actor, "version.edited", {"id": vid, "payload": payload, "hash": payload_hash(payload), "notes": notes})

    def versions(self, actor, config=None):
        self._need(actor, "versions.list")
        q = "SELECT id, config, number, state, payload_hash, parent, author, notes, created, updated, decided_by, decided_at FROM versions"
        rows = self.store.q(q + (" WHERE config=?" if config else "") + " ORDER BY config, number", (config,) if config else ())
        for r in rows:
            r["label"] = "%s v%d" % (r["config"], r["number"])
            if not auth.can(actor.role, "versions.read"):
                r.pop("notes", None)
        return rows

    def version(self, actor, vid):
        self._need(actor, "versions.read")
        v = self._version_row(vid)
        v["payload"] = json.loads(v["payload"]); v["label"] = "%s v%d" % (v["config"], v["number"])
        v["changes"] = self.store.q("SELECT id, summary, status, author, reviewer, created FROM changes WHERE version=? ORDER BY created", (vid,))
        v["deployments"] = self.store.q("SELECT id, target_kind, target_name, created_by, created FROM deployments WHERE version=? ORDER BY n", (vid,))
        v["next"] = list(TRANSITIONS[v["state"]])
        return v

    def diff(self, actor, a, b):
        self._need(actor, "diff.view")
        va, vb = self._version_row(a), self._version_row(b)
        return {"a": "%s v%d" % (va["config"], va["number"]), "b": "%s v%d" % (vb["config"], vb["number"]),
                "changes": _diff(json.loads(va["payload"]), json.loads(vb["payload"]))}

    # ------------------------------------------------------------------ change requests (candidates)
    def request_change(self, actor, vid, payload, summary, rationale):
        v = self._version_row(vid)
        self._need(actor, "changes.request")
        if v["state"] != "candidate":
            raise Conflict("a change request is for a candidate (a development version is edited directly; a released one is forked)")
        summary, rationale = self._text(summary, 5, "a summary"), self._text(rationale, 10, "a rationale")
        self._payload(payload)
        if not _diff(json.loads(v["payload"]), payload):
            raise FleetError("the proposed payload is the same as the candidate's")
        cid = short_id("c")
        self._emit(actor, "change.requested", {"id": cid, "version": vid, "summary": summary, "rationale": rationale, "payload": payload, "hash": payload_hash(payload)})
        return cid

    def changes(self, actor, status=None):
        self._need(actor, "changes.view")
        rows = self.store.q("SELECT id, version, summary, rationale, status, author, reviewer, comment, created, decided FROM changes"
                            + (" WHERE status=?" if status else "") + " ORDER BY created DESC", (status,) if status else ())
        for r in rows:
            v = self.store.one("SELECT config, number FROM versions WHERE id=?", (r["version"],))
            r["label"] = "%s v%d" % (v["config"], v["number"]) if v else r["version"]
        return rows

    def change_diff(self, actor, cid):
        self._need(actor, "diff.view")
        c = self.store.one("SELECT * FROM changes WHERE id=?", (cid,))
        if c is None:
            raise NotFound("no change %s" % cid)
        v = self._version_row(c["version"])
        return _diff(json.loads(v["payload"]), json.loads(c["payload"]))

    def review_change(self, actor, cid, decision, comment=""):
        self._need(actor, "changes.review")
        c = self.store.one("SELECT * FROM changes WHERE id=?", (cid,))
        if c is None:
            raise NotFound("no change %s" % cid)
        if c["status"] != "open":
            raise Conflict("this change is already %s" % c["status"])
        if decision not in ("approve", "reject"):
            raise FleetError("decide approve or reject")
        if actor.username == c["author"]:
            raise Denied("a change is reviewed by someone other than its author")
        if decision == "reject":
            comment = self._text(comment, 5, "a reason for rejecting")
        if self._version_row(c["version"])["state"] != "candidate":
            raise Conflict("the version is no longer a candidate")
        self._emit(actor, "change.reviewed", {"id": cid, "decision": decision, "comment": comment})

    # ------------------------------------------------------------------ promotion
    def policy(self):
        return {"require_canary": self.store.meta("require_canary", "1") == "1"}

    def set_policy(self, actor, require_canary):
        self._need(actor, "policy.manage")
        self.store.set_meta("require_canary", "1" if require_canary else "0")

    def promote(self, actor, vid, to, reason="", override_reason=""):
        v = self._version_row(vid)
        frm = v["state"]
        if to not in TRANSITIONS.get(frm, ()):
            raise Conflict("a %s version cannot become %s" % (frm, to))
        label = "%s v%d" % (v["config"], v["number"])
        if frm == "development" and to == "candidate":
            self._need(actor, "versions.promote")
            if len((v["notes"] or "").strip()) < 10:
                raise FleetError("document the version before it becomes a candidate: its notes need at least 10 characters")
        elif frm == "candidate" and to == "released":
            self._need(actor, "versions.release")
            reason = self._text(reason, 5, "release notes")
            if self.store.one("SELECT COUNT(*) AS n FROM changes WHERE version=? AND status='open'", (vid,))["n"]:
                raise Conflict("%s has open change requests: review them first" % label)
            if self.policy()["require_canary"] and not self._canary_ok(vid):
                if not (override_reason and auth.can(actor.role, "admin.override") and len(override_reason.strip()) >= 10):
                    raise Conflict("%s has not completed a testing deployment: deploy it to a testing group and wait for every robot to apply it (an admin may override with a reason)" % label)
                reason += " [override: %s]" % override_reason.strip()
            if actor.username == v["author"]:
                if not (override_reason and auth.can(actor.role, "admin.override") and len(override_reason.strip()) >= 10):
                    raise Denied("a version is released by someone other than its author (an admin may override with a reason)")
                reason += " [two-person override: %s]" % override_reason.strip()
        elif frm == "candidate" and to == "development":
            self._need(actor, "versions.promote")
            reason = self._text(reason, 5, "a reason")
        elif to == "retired":
            self._need(actor, "versions.retire")
            reason = self._text(reason, 5, "a reason")
        self._emit(actor, "version.state_changed", {"id": vid, "from": frm, "to": to, "reason": reason})

    def _canary_ok(self, vid):
        for d in self.store.q("SELECT id FROM deployments WHERE version=?", (vid,)):
            rows = self.store.q("SELECT status FROM deployment_robots WHERE deployment=?", (d["id"],))
            if rows and all(r["status"] == "applied" for r in rows):
                return True
        return False

    # ------------------------------------------------------------------ deployment
    def deploy(self, actor, vid, target_kind, target_name=None, note=""):
        """Send a version to the whole fleet, a group, or one robot, within the rules for its state."""
        v = self._version_row(vid)
        cfg = self.store.one("SELECT robot_type FROM configs WHERE name=?", (v["config"],))
        state = v["state"]
        if state == "retired":
            raise Conflict("a retired version is not deployed")
        self._need(actor, {"development": "deploy.dev", "candidate": "deploy.candidate", "released": "deploy.release"}[state])
        if target_kind == "fleet":
            robots = [r["id"] for r in self.store.q("SELECT id FROM robots WHERE retired=0")]
            target_name = target_name or "fleet"
            kinds = set()
        elif target_kind == "group":
            g = self.store.one("SELECT * FROM groups WHERE name=?", (target_name,))
            if g is None:
                raise NotFound("no group %s" % target_name)
            robots = [r["robot"] for r in self.store.q("SELECT robot FROM group_members WHERE grp=? ORDER BY robot", (target_name,))]
            kinds = {g["kind"]}
        elif target_kind == "robot":
            if not self.store.one("SELECT 1 FROM robots WHERE id=? AND retired=0", (target_name,)):
                raise NotFound("no robot %s" % target_name)
            robots, kinds = [target_name], set()
        else:
            raise FleetError("deploy to fleet, group or robot")
        if state in ("development", "candidate"):
            allowed = ("development",) if state == "development" else ("testing", "development")
            if target_kind == "fleet":
                raise Conflict("a %s version is never deployed to the whole fleet" % state)
            if target_kind == "group" and not (kinds & set(allowed)):
                raise Conflict("a %s version goes only to %s groups; %s is a %s group" % (state, " or ".join(allowed), target_name, next(iter(kinds))))
            if target_kind == "robot":
                gk = {g["kind"] for g in self.store.q("SELECT g.kind FROM groups g JOIN group_members m ON m.grp=g.name WHERE m.robot=?", (target_name,))}
                if not (gk & set(allowed)):
                    raise Conflict("a %s version goes only to robots in a %s group; put %s in one first (Groups page)" % (state, " or ".join(allowed), target_name))
        matching = [r for r in robots if self.store.one("SELECT type FROM robots WHERE id=?", (r,))["type"] == cfg["robot_type"]]
        skipped = len(robots) - len(matching)
        if not matching:
            raise Conflict("no robot of type %s in that target" % cfg["robot_type"])
        if target_kind == "robot" and skipped:
            raise Conflict("%s is not a %s" % (target_name, cfg["robot_type"]))
        did = short_id("d")
        self._emit(actor, "deployment.created", {"id": did, "version": vid, "target_kind": target_kind, "target_name": target_name,
                                                 "robots": matching, "note": (note + (" (skipped %d robot(s) of other types)" % skipped if skipped else "")).strip()})
        self.push(did)
        return did

    def push(self, did):
        """Send the deployment's version to every target robot that runs AxonDrive (has an endpoint); others fetch it through the agent."""
        from . import discovery
        d = self.store.one("SELECT * FROM deployments WHERE id=?", (did,))
        v = self._version_row(d["version"])
        out = {}
        for r in self.store.q("SELECT dr.robot, ro.endpoint FROM deployment_robots dr JOIN robots ro ON ro.id=dr.robot WHERE dr.deployment=?", (did,)):
            if not r["endpoint"]:
                continue
            ok, msg = discovery.push_to_robot(self, r["robot"], r["endpoint"], v)
            out[r["robot"]] = msg
            self.store.append("fleet", "deployment.robot_status", {"deployment": did, "robot": r["robot"], "status": "sent" if ok else "unreachable", "hash": None})
        return out

    # ------------------------------------------------------------------ discovery
    def scan(self, actor, seconds=4.0):
        self._need(actor, "robots.view")
        from . import discovery
        found = discovery.scan(seconds, self.scan_port)
        self._last_scan = found
        return discovery.mark_known(self, found)

    def import_found(self, actor, fleet_url, ids=None, group="development"):
        self._need(actor, "robots.manage")
        from . import discovery
        found = getattr(self, "_last_scan", None) or {}
        if not found:
            raise FleetError("scan first")
        return discovery.import_robots(self, actor, found, fleet_url, group, ids)

    def deployments(self, actor):
        self._need(actor, "deployments.view")
        rows = self.store.q("SELECT d.*, v.config, v.number, v.state FROM deployments d JOIN versions v ON v.id=d.version ORDER BY d.n DESC")
        for d in rows:
            d["label"] = "%s v%d" % (d["config"], d["number"])
            d["counts"] = {r["status"]: r["n"] for r in self.store.q("SELECT status, COUNT(*) AS n FROM deployment_robots WHERE deployment=? GROUP BY status", (d["id"],))}
        return rows

    def deployment(self, actor, did):
        self._need(actor, "deployments.view")
        d = self.store.one("SELECT * FROM deployments WHERE id=?", (did,))
        if d is None:
            raise NotFound("no deployment %s" % did)
        d["robots"] = self.store.q("SELECT robot, status, updated FROM deployment_robots WHERE deployment=? ORDER BY robot", (did,))
        return d

    # ------------------------------------------------------------------ the robot's side
    def _robot_auth(self, robot_id, key):
        r = self.store.one("SELECT * FROM robots WHERE id=? AND retired=0", (robot_id or "",))
        if r is None or not key or not auth.verify_password(key, r["key_salt"], r["key_hash"]):
            raise Denied("unknown robot or wrong key")
        return r

    def robot_assignment(self, robot_id, key):
        """What this robot should run: the payload of the version of its latest deployment (None when nothing is assigned)."""
        self._robot_auth(robot_id, key)
        a = self.store.one("""SELECT d.id AS deployment, v.id AS version, v.config, v.number, v.state, v.payload, v.payload_hash FROM deployment_robots dr
                              JOIN deployments d ON d.id=dr.deployment JOIN versions v ON v.id=d.version WHERE dr.robot=? ORDER BY d.n DESC LIMIT 1""", (robot_id,))
        if a is None:
            return None
        a["payload"] = json.loads(a["payload"]); a["label"] = "%s v%d" % (a["config"], a["number"])
        return a

    def robot_log(self, robot_id, key, session, lines):
        self._robot_auth(robot_id, key)
        lines = [str(x)[:400] for x in (lines or [])][:500]
        if lines:
            self.store.append("robot:" + robot_id, "robot.log", {"robot": robot_id, "session": session or "", "lines": lines})
        return len(lines)

    def robot_test_result(self, robot_id, key, session, report, monitor=None, report_file="", analysis=None, files=None):
        self._robot_auth(robot_id, key)
        if not isinstance(report, dict) or not report.get("test_id"):
            raise FleetError("a test result needs a report with a test_id")
        mon = {str(k)[:40]: str(v)[:2_000_000] for k, v in (monitor or {}).items()}
        rid = short_id("t")
        self.store.append("robot:" + robot_id, "robot.test_result", {"id": rid, "robot": robot_id, "session": session or "", "report": report, "monitor": mon,
                                                                       "report_file": report_file, "analysis": analysis if isinstance(analysis, dict) else {},
                                                                       "files": files if isinstance(files, dict) else {}})
        return {"ok": True, "id": rid}

    # ------------------------------------------------------------------ the robot's files (same machine, same root: ~/repos/axondrive beside ~/repos/axonfleet)
    def robot_file(self, actor, rid, which, motor=None):
        """A test result's file from AxonDrive's own folder when it is on this machine: report_csv | report_json | report_txt | analysis | monitor (with motor).
        Returns (path, text) or raises NotFound. Only files under the robot's recorded root and only the recorded names are served."""
        self._need(actor, "deployments.view")
        r = self.store.one("SELECT files FROM test_results WHERE id=?", (rid,))
        if r is None:
            raise NotFound("no test result %s" % rid)
        files = json.loads(r["files"] or "{}")
        root = files.get("root") or ""
        rel = files.get("monitor", {}).get(motor) if which == "monitor" else files.get(which)
        if not root or not rel:
            raise NotFound("no such file for this result")
        import os
        path = os.path.realpath(os.path.join(root, rel))
        if not path.startswith(os.path.realpath(root) + os.sep) or not os.path.exists(path):
            raise NotFound("the file is not on this machine (%s)" % rel)
        with open(path, encoding="utf-8", errors="replace") as fh:
            return path, fh.read()

    @staticmethod
    def _uid(prefix, n):
        """Short sequential ids: T-001 (test), L-001 (session log), A-001-ML_001 (a motor's analysis of test 1)."""
        return "%s-%03d" % (prefix, int(n or 0))

    def _session_n(self, session):
        r = self.store.one("SELECT n FROM sessions WHERE session=?", (session,))
        return r["n"] if r else 0

    @staticmethod
    def _ended(started, duration):
        from datetime import datetime, timedelta
        try:
            return (datetime.strptime(started, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=float(duration or 0))).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return ""

    def tests(self, actor, robot=None, limit=200):
        """Test results, newest first: the index of the fleet's test report repository."""
        self._need(actor, "deployments.view")
        q = "SELECT id, robot, session, test_id, name, outcome, started, duration_s, dut, serial, report_file, ts, report, analysis, monitor, files, n FROM test_results"
        rows = self.store.q(q + (" WHERE robot=?" if robot else "") + " ORDER BY n DESC LIMIT ?", ((robot,) if robot else ()) + (int(limit),))
        for r in rows:
            an = json.loads(r.pop("analysis") or "{}"); mon = json.loads(r.pop("monitor") or "{}"); fl = json.loads(r.pop("files") or "{}")
            r["motors"] = sorted(set(an) | set(mon) | set(fl.get("monitor", {})))                    # the recordings (analysis) of this test
            r["log_uid"] = self._uid("L", self._session_n(r["session"])) if r["session"] else ""
            rep = json.loads(r.pop("report") or "{}")
            r["uid"] = self._uid("T", r["n"]); r["ended"] = self._ended(r["started"], r["duration_s"])
            r["version"] = str(rep.get("version") or "") or ("AxonDrive %s" % rep["axondrive"] if rep.get("axondrive") else "")
            r["description"] = rep.get("description", ""); r["notes"] = rep.get("notes", "")
        return rows

    def analyses(self, actor, robot=None, limit=300):
        """One row per recorded motor of every test result, newest first: the index of the recordings and their analysis."""
        self._need(actor, "deployments.view")
        out = []
        q = "SELECT id, robot, session, test_id, outcome, started, duration_s, ts, analysis, files, monitor, n FROM test_results"
        for r in self.store.q(q + (" WHERE robot=?" if robot else "") + " ORDER BY n DESC LIMIT ?", ((robot,) if robot else ()) + (int(limit),)):
            an = json.loads(r["analysis"] or "{}"); files = json.loads(r["files"] or "{}"); mon = json.loads(r["monitor"] or "{}")
            motors = sorted(set(an) | set(mon) | set(files.get("monitor", {})))
            tuid = self._uid("T", r["n"])
            for m in motors:
                a = an.get(m) or {}
                out.append({"uid": "A-%s-%s" % (tuid[2:], m), "test": r["id"], "test_uid": tuid, "robot": r["robot"], "motor": m, "test_id": r["test_id"], "outcome": r["outcome"],
                            "session": r["session"], "log_uid": self._uid("L", self._session_n(r["session"])) if r["session"] else "",
                            "started": r["started"], "ended": self._ended(r["started"], a.get("duration_s") or r["duration_s"]), "samples": a.get("samples"), "rate_hz": a.get("rate_hz"),
                            "duration_s": a.get("duration_s"), "file": (files.get("monitor") or {}).get(m, ""), "has_analysis": bool(a.get("signals")),
                            "tracking": {k: {"max_abs": v["max_abs"], "rms": v["rms"], "unit": v["unit"], "label": v["label"]} for k, v in (a.get("tracking") or {}).items()}})
        return out

    def test_result(self, actor, rid):
        self._need(actor, "deployments.view")
        r = self.store.one("SELECT * FROM test_results WHERE id=?", (rid,))
        if r is None:
            raise NotFound("no test result %s" % rid)
        r["report"] = json.loads(r["report"]); mon = json.loads(r["monitor"] or "{}"); r["monitor"] = mon
        r["uid"] = self._uid("T", r["n"]); r["log_uid"] = self._uid("L", self._session_n(r["session"])) if r["session"] else ""
        r["analysis"] = json.loads(r["analysis"] or "{}"); r["files"] = json.loads(r["files"] or "{}")
        import os
        root = r["files"].get("root") or ""
        r["files_local"] = {k: bool(v) and os.path.exists(os.path.join(root, v)) for k, v in r["files"].items() if isinstance(v, str) and k != "root"}
        r["files_local"]["monitor"] = {k: os.path.exists(os.path.join(root, v)) for k, v in r["files"].get("monitor", {}).items()}
        return r

    def logs(self, actor, robot=None, text="", session=None, limit=300, before=None):
        """Status log lines of the robots' AxonDrive sessions, newest first; text: every word must appear in the line."""
        self._need(actor, "audit.view")
        q, args = "SELECT n, robot, session, ts, line FROM logs WHERE 1=1", []
        if robot:
            q += " AND robot=?"; args.append(robot)
        if session:
            q += " AND session=?"; args.append(session)
        for w in (text or "").split():
            q += " AND line LIKE ?"; args.append("%" + w + "%")
        if before:
            q += " AND n<?"; args.append(int(before))
        q += " ORDER BY n DESC LIMIT ?"; args.append(min(int(limit), 2000))
        return self.store.q(q, args)

    def search_logs(self, actor, pattern, robot=None, max_lines=200000):
        """Sessions whose Status Log matches a regular expression (case-insensitive), newest first, with the match count and the line
        number of the first match in that session. A bad pattern raises FleetError with the regex error."""
        self._need(actor, "audit.view")
        import re
        try:
            rx = re.compile(pattern, re.IGNORECASE) if pattern else None
        except re.error as e:
            raise FleetError("bad regular expression: %s" % e)
        q, args = "SELECT n, robot, session, ts, line FROM logs", []
        if robot:
            q += " WHERE robot=?"; args.append(robot)
        q += " ORDER BY n DESC LIMIT ?"; args.append(int(max_lines))
        per = {}
        for r in self.store.q(q, args):
            k = (r["robot"], r["session"])
            s = per.setdefault(k, {"robot": r["robot"], "session": r["session"], "uid": self._uid("L", self._session_n(r["session"])), "first": r["ts"], "last": r["ts"], "lines": 0, "matches": 0, "first_match": None})
            s["lines"] += 1; s["first"] = r["ts"]                             # rows come newest first: the last one seen is the earliest
            if rx is not None and rx.search(r["line"] or ""):
                s["matches"] += 1; s["first_match"] = s["lines"] - 1          # index from the end; fixed up below
        out = []
        for s in per.values():
            if rx is None or s["matches"]:
                if s["first_match"] is not None:
                    s["first_match"] = s["lines"] - 1 - s["first_match"]   # index in chronological order
                out.append(s)
        out.sort(key=lambda s: s["last"], reverse=True)
        return out

    def sessions(self, actor, robot=None):
        self._need(actor, "audit.view")
        rows = self.store.q("SELECT robot, session, MIN(ts) AS first, MAX(ts) AS last, COUNT(*) AS lines FROM logs" + (" WHERE robot=?" if robot else "") +
                            " GROUP BY robot, session ORDER BY last DESC LIMIT 200", (robot,) if robot else ())
        tests_by = {}
        for t in self.store.q("SELECT id, session, test_id, outcome, started, ts, analysis, monitor FROM test_results ORDER BY ts DESC"):
            motors = sorted(set(json.loads(t["analysis"] or "{}")) | set(json.loads(t["monitor"] or "{}")))
            tests_by.setdefault(t["session"], []).append({"id": t["id"], "test_id": t["test_id"], "outcome": t["outcome"], "motors": motors})
        for r in rows:
            r["uid"] = self._uid("L", self._session_n(r["session"]))
            r["tests"] = tests_by.get(r["session"], [])
        return rows

    def robot_report(self, robot_id, key, version, hash_, drift=(), status="ok", activity=None):
        """The robot says which version it runs, the hash of its configuration, the paths that differ locally from that version, and what it
        is doing now (activity: cycles, motors, enabled, estop, link, test, ...), which the dashboard shows live and the alerts watch."""
        self._robot_auth(robot_id, key)
        act = {k: v for k, v in (activity or {}).items() if isinstance(k, str) and len(str(v)) < 200}
        self.store.append("robot:" + robot_id, "robot.reported", {"robot": robot_id, "version": version, "hash": hash_, "drift": list(drift)[:200], "status": status,
                                                                    "activity": act})
        a = self.store.one("""SELECT d.id AS deployment, dr.status, v.payload_hash FROM deployment_robots dr JOIN deployments d ON d.id=dr.deployment
                             JOIN versions v ON v.id=d.version WHERE dr.robot=? ORDER BY d.n DESC LIMIT 1""", (robot_id,))
        if a:
            new = "failed" if status == "failed" else ("applied" if hash_ == a["payload_hash"] else ("pending" if a["status"] == "applied" else None))
            if new and new != a["status"]:
                self.store.append("robot:" + robot_id, "deployment.robot_status", {"deployment": a["deployment"], "robot": robot_id, "status": new, "hash": hash_})
        return self.robot_state(robot_id)

    @staticmethod
    def _age(ts):
        from datetime import datetime, timezone
        try:
            return round((datetime.now(timezone.utc) - datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            return None

    STALE_S = 90

    def alerts(self, actor):
        """Warnings and alerts, newest-worst first: each {"key", "level": alert|warning, "robot", "text", "acked"}."""
        self._need(actor, "dashboard.view")
        out = []
        add = lambda key, level, robot, text: out.append({"key": key, "level": level, "robot": robot, "text": text})
        for r in self.store.q("SELECT id, retired FROM robots WHERE retired=0"):
            st = self.robot_state(r["id"]); a = st.get("activity") or {}
            if st["sync"] == "drift":
                add("drift:%s" % r["id"], "warning", r["id"], "configuration differs locally from %s: %s" % (st["assigned"]["label"], ", ".join(st["drift"][:3])))
            if st["sync"] == "no_report":
                add("noreport:%s" % r["id"], "warning", r["id"], "assigned %s but has never reported" % st["assigned"]["label"])
            if st["sync"] == "update_pending":
                add("pending:%s" % r["id"], "warning", r["id"], "has not applied %s yet" % st["assigned"]["label"])
            if st.get("reported") and st.get("age_s") is not None and st["age_s"] > self.STALE_S:
                add("stale:%s" % r["id"], "alert", r["id"], "no report for %d s (last: %s)" % (st["age_s"], st["reported"]["ts"][:19]))
            if st.get("reported") and st["reported"]["status"] == "failed":
                add("failed:%s" % r["id"], "alert", r["id"], "reported a failure applying its configuration")
            if a.get("estop"):
                add("estop:%s" % r["id"], "alert", r["id"], "E-STOP is asserted")
            if a.get("link_lost"):
                add("link:%s" % r["id"], "alert", r["id"], "EtherCAT link lost")
            if a.get("faults"):
                add("fault:%s" % r["id"], "alert", r["id"], "drive faults: %s" % a["faults"])
            if a.get("last_test") and str(a.get("last_result", "")).upper() not in ("", "PASS", "RUNNING"):
                add("test:%s:%s" % (r["id"], a["last_test"]), "warning", r["id"], "test %s ended %s" % (a["last_test"], a["last_result"]))
        for d in self.store.q("SELECT dr.deployment, dr.robot, dr.updated FROM deployment_robots dr WHERE dr.status='unreachable'"):
            add("unreach:%s:%s" % (d["deployment"], d["robot"]), "warning", d["robot"], "deployment %s could not be delivered (robot unreachable)" % d["deployment"])
        for c in self.store.q("SELECT id, summary, created FROM changes WHERE status='open'"):
            if (self._age(c["created"]) or 0) > 2 * 86400:
                add("review:%s" % c["id"], "warning", "", "change request '%s' has waited %d days for review" % (c["summary"], self._age(c["created"]) // 86400))
        n = self.store.one("SELECT COUNT(*) AS n FROM conflicts")["n"]
        if n:
            add("conflicts", "warning", "", "%d sync conflict(s): see the audit page" % n)
        acked = {r["key"]: r for r in self.store.q("SELECT * FROM alerts_ack")}
        for o in out:
            o["acked"] = o["key"] in acked
            o["acked_by"] = acked[o["key"]]["who"] if o["acked"] else ""
        out.sort(key=lambda o: (o["acked"], o["level"] != "alert", o["robot"]))
        return out

    def acknowledge(self, actor, key):
        self._need(actor, "limited_edit" and "changes.request")
        self._emit(actor, "alert.acknowledged", {"key": key})

    # ------------------------------------------------------------------ overview and audit
    def dashboard(self, actor):
        self._need(actor, "dashboard.view")
        robots = self.robots(actor)
        sync = {}
        for r in robots:
            sync[r["sync"]] = sync.get(r["sync"], 0) + 1
        states = {r["state"]: r["n"] for r in self.store.q("SELECT state, COUNT(*) AS n FROM versions GROUP BY state")}
        al = self.alerts(actor)
        # one box per group: its robots, their types, and the configuration versions they run (with the version's state)
        by_id = {r["id"]: r for r in robots}
        fleets = []
        order = {"development": 0, "testing": 1, "production": 2, "other": 3}
        for g in sorted(self.store.q("SELECT * FROM groups"), key=lambda g: (order.get(g["kind"], 9), g["name"])):
            members = [m["robot"] for m in self.store.q("SELECT robot FROM group_members WHERE grp=? ORDER BY robot", (g["name"],))]
            rs = [by_id[m] for m in members if m in by_id]
            by_type, running = {}, {}
            for r in rs:
                by_type[r["type"]] = by_type.get(r["type"], 0) + 1
                a = r.get("assigned")
                if a:
                    key = a["label"] + "|" + a["state"]
                    running[key] = running.get(key, 0) + 1
            fleets.append({"name": g["name"], "kind": g["kind"], "description": g["description"], "total": len(rs), "by_type": by_type,
                           "running": [{"label": k.split("|")[0], "state": k.split("|")[1], "robots": n} for k, n in sorted(running.items())],
                           "unassigned": sum(1 for r in rs if not r.get("assigned"))})
        loose = [r for r in robots if not r["groups"]]
        if loose:
            bt = {}
            for r in loose:
                bt[r["type"]] = bt.get(r["type"], 0) + 1
            fleets.append({"name": "not in a group", "kind": "", "description": "robots imported but not yet placed in a group", "total": len(loose), "by_type": bt, "running": [], "unassigned": len(loose)})
        return {"node": self.node_id, "fleets": fleets, "reviews": self.review_counts(), "robots": len(robots), "sync": sync, "versions": states, "groups": len(self.store.q("SELECT 1 FROM groups")),
                "alerts": al, "alert_counts": {"alert": sum(1 for a in al if a["level"] == "alert" and not a["acked"]), "warning": sum(1 for a in al if a["level"] == "warning" and not a["acked"])},
                "live": [{"id": r["id"], "sync": r["sync"], "age_s": r.get("age_s"), "activity": r.get("activity", {}), "assigned": (r["assigned"] or {}).get("label", "")} for r in robots],
                "open_changes": self.store.one("SELECT COUNT(*) AS n FROM changes WHERE status='open'")["n"],
                "active_deployments": self.store.one("SELECT COUNT(DISTINCT deployment) AS n FROM deployment_robots WHERE status='pending'")["n"],
                "conflicts": self.store.one("SELECT COUNT(*) AS n FROM conflicts")["n"], "events": self.store.one("SELECT COUNT(*) AS n FROM events")["n"],
                "policy": self.policy()}

    # ------------------------------------------------------------------ per-user settings (how the pages look for this user)
    PREFS = {"dashboard": ("summary", "detail")}

    def prefs(self, actor):
        out = {}
        for k, choices in self.PREFS.items():
            v = self.store.meta("pref:%s:%s" % (actor.username, k), choices[0])
            out[k] = v if v in choices else choices[0]
        return out

    def set_pref(self, actor, key, value):
        if key not in self.PREFS or value not in self.PREFS[key]:
            raise FleetError("no such setting or value")
        self.store.set_meta("pref:%s:%s" % (actor.username, key), value)

    def audit(self, actor, limit=200, who=None, kind=None, before=None):
        self._need(actor, "audit.view")
        rows = self.store.events(limit=min(int(limit), 1000), actor=who, type_prefix=kind, before_lamport=before)
        for r in rows:
            if r["type"].startswith("user."):
                r["payload"] = {k: v for k, v in r["payload"].items() if k not in ("salt", "pw_hash")}
            elif r["type"] == "robot.registered":
                r["payload"] = {k: v for k, v in r["payload"].items() if k not in ("key_salt", "key_hash")}
            elif r["type"] in ("version.created", "version.edited", "change.requested"):
                r["payload"] = {k: v for k, v in r["payload"].items() if k != "payload"}
        return rows

    def conflicts(self, actor):
        self._need(actor, "audit.view")
        return self.store.q("SELECT c.event_id, c.reason, e.actor, e.type, e.ts FROM conflicts c JOIN events e ON e.id=c.event_id ORDER BY e.lamport")
