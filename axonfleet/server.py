"""The AxonFleet HTTP server: the JSON API, the web page, peer sync and the robot endpoints. Standard library only.

Runs the same on Linux, macOS and Windows (python -m axonfleet serve). Sessions are cookies (HttpOnly, SameSite=Strict) and every
state-changing request carries the session's CSRF token in X-AxF-CSRF. --read-only makes every user view-only on this host (the remote
web interface): the API refuses writes whatever the role. Peer sync requests are signed with the shared secret (sync.py).
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, auth, sync
from .service import Denied, Fleet, FleetError, Locked, User

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
SESSION_S = 8 * 3600


class App:
    def __init__(self, fleet: Fleet, read_only=False, fleet_url=None):
        self.fleet, self.read_only, self.fleet_url = fleet, read_only, fleet_url
        self.sessions = {}                                    # token -> {user, csrf, until}
        self.lock = threading.Lock()

    # ---------------------------------------------------------------- sessions
    def new_session(self, user: User):
        tok, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with self.lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v["until"] > time.time()}
            self.sessions[tok] = {"user": user, "csrf": csrf, "until": time.time() + SESSION_S}
        return tok, csrf

    def session(self, tok):
        s = self.sessions.get(tok or "")
        if s and s["until"] > time.time():
            s["until"] = time.time() + SESSION_S
            u = self.fleet.user(s["user"].username)           # the role may have changed since login
            return dict(s, user=u) if u else None
        return None

    def drop(self, tok):
        self.sessions.pop(tok or "", None)

    # ---------------------------------------------------------------- the API
    def api(self, method, path, query, body, sess):
        f, u = self.fleet, (sess["user"] if sess else None)
        if self.read_only and u is not None:
            u = User(u.username, "view" if auth.RANK[u.role] >= auth.RANK["view"] else u.role)
        parts = [p for p in path.split("/") if p][1:]         # after "api"
        g = lambda k, d=None: (query.get(k, [d]) or [d])[0]
        need_login = lambda: (_ for _ in ()).throw(Denied("sign in first")) if u is None else None
        if parts == ["info"]:
            return {"version": __version__, "node": f.node_id, "read_only": self.read_only, "needs_bootstrap": not f.has_users(), "roles": list(auth.ROLES), "labels": auth.LABELS}
        if parts == ["bootstrap"] and method == "POST":
            user = f.bootstrap_admin(body["username"], body["password"])
            return {"ok": True, "username": user.username}
        if parts == ["login"] and method == "POST":
            user = f.login(body.get("username", ""), body.get("password", ""))
            tok, csrf = self.new_session(user)
            return {"ok": True, "username": user.username, "role": user.role, "csrf": csrf, "_set_cookie": tok,
                    "permissions": auth.permissions_of("view" if self.read_only else user.role)}
        if parts == ["logout"] and method == "POST":
            return {"ok": True, "_clear_cookie": True}
        if parts == ["me"]:
            need_login()
            return {"username": u.username, "role": u.role, "permissions": auth.permissions_of(u.role), "read_only": self.read_only,
                    "warnings": f.warnings_for_admin() if auth.can(u.role, "users.manage") else [], "csrf": sess["csrf"]}
        if method == "POST" and self.read_only:
            raise Denied("this host is read-only: make changes on the fleet host")
        need_login()
        if parts == ["prefs"]:
            if method == "POST":
                for k, v in body.items():
                    f.set_pref(u, k, v)
            return f.prefs(u)
        if parts == ["dashboard"]:
            return f.dashboard(u)
        if parts == ["robots"]:
            if method == "POST":
                key = f.register_robot(u, body["id"], body["type"], body.get("name"), body.get("tags", []), body.get("notes", ""))
                return {"ok": True, "key": key}
            return f.robots(u)
        if parts == ["tests"]:
            return f.tests(u, g("robot"), int(g("limit", 200)))
        if len(parts) == 2 and parts[0] == "tests":
            return f.test_result(u, parts[1])
        if len(parts) == 3 and parts[0] == "tests" and parts[2] == "file":
            path, text = f.robot_file(u, parts[1], g("which", ""), g("motor"))
            return {"path": path, "text": text}
        if parts == ["analyses"]:
            return f.analyses(u, g("robot"), int(g("limit", 300)))
        if parts == ["logs"]:
            return f.logs(u, g("robot"), g("q", ""), g("session"), int(g("limit", 300)), g("before"))
        if parts == ["logs", "search"]:
            return f.search_logs(u, g("q", ""), g("robot"))
        if parts == ["sessions"]:
            return f.sessions(u, g("robot"))
        if parts == ["alerts"]:
            return f.alerts(u)
        if parts == ["alerts", "ack"] and method == "POST":
            f.acknowledge(u, body["key"]); return {"ok": True}
        if parts == ["scan"] and method == "POST":
            return {"found": f.scan(u, float(body.get("seconds", 4)))}
        if parts == ["import_robots"] and method == "POST":
            host = self.fleet_url or ("http://%s" % body.get("host", "127.0.0.1:8470"))
            return {"report": f.import_found(u, host, body.get("ids"), body.get("group", "development"))}
        if len(parts) == 2 and parts[0] == "robots" and method == "POST":
            f.update_robot(u, parts[1], **body); return {"ok": True}
        if parts == ["groups"]:
            if method == "POST":
                f.create_group(u, body["name"], body.get("kind", "other"), body.get("description", "")); return {"ok": True}
            return f.groups(u)
        if len(parts) == 3 and parts[0] == "groups" and method == "POST":
            if parts[2] == "rename":
                f.rename_group(u, parts[1], body["to"]); return {"ok": True}
            if parts[2] == "update":
                f.update_group(u, parts[1], body.get("description"), body.get("kind")); return {"ok": True}
            if parts[2] == "add":
                rid = f.add_member(u, parts[1], body["robot"]); return {"ok": True, "review": rid}
            f.remove_member(u, parts[1], body["robot"]); return {"ok": True}
        if parts == ["configs"]:
            if method == "POST":
                f.create_config(u, body["name"], body["robot_type"], body.get("description", "")); return {"ok": True}
            return f.configs(u)
        if parts == ["versions"]:
            if method == "POST":
                return {"ok": True, "id": f.create_version(u, body["config"], body["payload"], body.get("notes", ""))}
            return f.versions(u, g("config"))
        if len(parts) >= 2 and parts[0] == "versions":
            vid = parts[1]
            if len(parts) == 2:
                if method == "POST":
                    f.edit_version(u, vid, body["payload"], body.get("notes")); return {"ok": True}
                return f.version(u, vid)
            act = parts[2]
            if act == "fork" and method == "POST":
                return {"ok": True, "id": f.fork_version(u, vid, body.get("notes", ""))}
            if act == "promote" and method == "POST":
                f.promote(u, vid, body["to"], body.get("reason", ""), body.get("override_reason", "")); return {"ok": True}
            if act == "deploy" and method == "POST":
                return {"ok": True, "id": f.deploy(u, vid, body["target_kind"], body.get("target_name"), body.get("note", ""))}
            if act == "request" and method == "POST":
                return {"ok": True, "id": f.request_change(u, vid, body["payload"], body.get("summary", ""), body.get("rationale", ""))}
            if act == "diff":
                return f.diff(u, vid, g("to", vid))
        if parts == ["reviews"]:
            if method == "POST":
                return {"ok": True, "id": f.request_move(u, body.get("robots") or [], body.get("group", ""), body.get("description", ""))}
            return f.reviews(u, g("status"))
        if len(parts) == 2 and parts[0] == "reviews":
            return f.review(u, parts[1])
        if len(parts) == 3 and parts[0] == "reviews" and method == "POST":
            if parts[2] == "complete":
                f.complete_review(u, parts[1], body.get("title", ""), body.get("description", ""), body.get("result", ""), body.get("reason", ""), bool(body.get("approved")), body.get("review_date")); return {"ok": True}
            if parts[2] == "delete":
                f.delete_review(u, parts[1]); return {"ok": True}
        if parts == ["reviewers"]:
            return f.reviewers(u)
        if len(parts) == 2 and parts[0] == "reviewers" and method == "POST":
            f.set_authority(u, parts[1], body["authority"], body.get("title")); return {"ok": True}
        if parts == ["changes"]:
            return f.changes(u, g("status"))
        if len(parts) == 3 and parts[0] == "changes":
            if parts[2] == "diff":
                return f.change_diff(u, parts[1])
            if parts[2] == "review" and method == "POST":
                f.review_change(u, parts[1], body["decision"], body.get("comment", "")); return {"ok": True}
        if parts == ["deployments"]:
            return f.deployments(u)
        if len(parts) == 2 and parts[0] == "deployments":
            return f.deployment(u, parts[1])
        if parts == ["audit"]:
            return f.audit(u, int(g("limit", 200)), g("who"), g("kind"), g("before"))
        if parts == ["conflicts"]:
            return f.conflicts(u)
        if parts == ["users"]:
            if method == "POST":
                f.create_user(u, body["username"], body["password"], body["role"], body.get("authority"), body.get("title", "")); return {"ok": True}
            return f.users(u)
        if len(parts) == 2 and parts[0] == "users" and method == "POST":
            if "role" in body:
                f.set_role(u, parts[1], body["role"])
            if "active" in body:
                f.set_active(u, parts[1], body["active"])
            if "password" in body:
                f.change_password(u, parts[1], body["password"])
            return {"ok": True}
        if parts == ["policy"]:
            if method == "POST":
                f.set_policy(u, bool(body.get("require_canary"))); return {"ok": True}
            return f.policy()
        if parts == ["sync", "status"]:
            return sync.status(f)
        if parts == ["sync", "now"] and method == "POST":
            if not auth.can(u.role, "sync.manage"):
                raise Denied("sync needs an admin")
            url, secret = f.store.meta("peer_url"), f.store.meta("sync_secret")
            if not (url and secret):
                raise FleetError("no peer configured: python -m axonfleet peer <url> <secret>")
            return sync.sync_with(f, url, secret)
        raise FleetError("no such API call: %s %s" % (method, path))

    # ---------------------------------------------------------------- peers and robots (no session; signed or keyed)
    def peer(self, method, path, body, headers):
        secret = self.fleet.store.meta("sync_secret")
        if not secret or not sync.check(secret, method, path, headers.get("X-AxF-Time", ""), body, headers.get("X-AxF-Sig", "")):
            raise Denied("bad or missing signature")
        st = self.fleet.store
        obj = json.loads(body.decode("utf-8")) if body else {}
        if path == "/api/sync/heads":
            return {"node": st.node_id, "heads": st.heads()}
        if path == "/api/sync/push":
            return st.ingest(obj.get("events", []))
        if path == "/api/sync/pull":
            return {"node": st.node_id, "events": st.since(obj.get("heads", {}))}
        raise FleetError("no such sync call")

    def robot(self, path, body):
        obj = json.loads(body.decode("utf-8")) if body else {}
        rid, key = obj.get("robot"), obj.get("key")
        if path == "/api/robot/assignment":
            a = self.fleet.robot_assignment(rid, key)
            return {"assignment": a}
        if path == "/api/robot/report":
            if self.read_only:
                raise Denied("this host is read-only: report to the fleet host")
            out = self.fleet.robot_report(rid, key, obj.get("version"), obj.get("hash"), obj.get("drift", []), obj.get("status", "ok"), obj.get("activity"))
            if obj.get("log"):
                out["logged"] = self.fleet.robot_log(rid, key, obj.get("session"), obj["log"])
            return out
        if path == "/api/robot/test_result":
            if self.read_only:
                raise Denied("this host is read-only")
            return self.fleet.robot_test_result(rid, key, obj.get("session"), obj.get("report"), obj.get("monitor"), obj.get("report_file", ""))
        raise FleetError("no such robot call")


class Handler(BaseHTTPRequestHandler):
    app: App = None
    server_version = "AxonFleet/" + __version__

    def log_message(self, fmt, *a):
        if os.environ.get("AXONFLEET_LOG"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % a))

    def _send(self, code, obj, set_cookie=None, clear=False):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if set_cookie:
            self.send_header("Set-Cookie", "axf=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d" % (set_cookie, SESSION_S))
        if clear:
            self.send_header("Set-Cookie", "axf=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, name):
        ctype = {"html": "text/html; charset=utf-8", "js": "application/javascript; charset=utf-8", "css": "text/css; charset=utf-8",
                 "png": "image/png", "svg": "image/svg+xml"}.get(name.rsplit(".", 1)[-1], "application/octet-stream")
        path = os.path.join(WEB, os.path.basename(name))
        if not os.path.exists(path):
            return self._send(404, {"error": "not found"})
        with open(path, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY"); self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
        self.end_headers(); self.wfile.write(data)

    def _cookie(self):
        c = self.headers.get("Cookie", "")
        for part in c.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "axf":
                return v
        return None

    def _handle(self, method):
        url = urllib.parse.urlsplit(self.path)
        path, query = url.path, urllib.parse.parse_qs(url.query)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if n > 40_000_000:
            return self._send(413, {"error": "too large"})
        try:
            if path.startswith("/api/sync/"):
                return self._send(200, self.app.peer(method, path, raw, self.headers))
            if path.startswith("/api/robot/"):
                return self._send(200, self.app.robot(path, raw))
            if path.startswith("/api/"):
                sess = self.app.session(self._cookie())
                body = json.loads(raw.decode("utf-8")) if raw else {}
                if method == "POST" and sess is not None and path not in ("/api/login", "/api/bootstrap", "/api/logout"):
                    if self.headers.get("X-AxF-CSRF", "") != sess["csrf"]:
                        return self._send(403, {"error": "missing or wrong CSRF token: reload the page"})
                out = self.app.api(method, path, query, body, sess)
                if isinstance(out, dict) and "_set_cookie" in out:
                    return self._send(200, {k: v for k, v in out.items() if k != "_set_cookie"}, set_cookie=out["_set_cookie"])
                if isinstance(out, dict) and out.get("_clear_cookie"):
                    self.app.drop(self._cookie()); return self._send(200, {"ok": True}, clear=True)
                return self._send(200, out)
            if method != "GET":
                return self._send(405, {"error": "method"})
            if path in ("/", "/index.html"):
                return self._file("index.html")
            if path.startswith("/static/"):
                return self._file(path[len("/static/"):])
            return self._send(404, {"error": "not found"})
        except FleetError as e:
            return self._send(e.code, {"error": str(e)})
        except (KeyError, TypeError, ValueError) as e:
            return self._send(400, {"error": "bad request: %s" % e})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def make_server(fleet, host="127.0.0.1", port=8470, read_only=False, fleet_url=None):
    app = App(fleet, read_only, fleet_url)
    cls = type("H", (Handler,), {"app": app})
    srv = ThreadingHTTPServer((host, port), cls)
    srv.app = app
    return srv
