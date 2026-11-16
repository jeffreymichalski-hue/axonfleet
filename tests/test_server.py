"""The HTTP server end to end on a loopback port: login, CSRF, roles, read-only host, two hosts syncing, and the robot agent."""
import json, os, tempfile, threading, time, urllib.request, urllib.error
from http.cookiejar import CookieJar
from common import *
from axonfleet.server import make_server
from axonfleet.service import Fleet
from axonfleet import sync, agent, axondrive_io


class Client:
    def __init__(self, url):
        self.url, self.csrf = url, None
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, method, path, body=None, csrf=True):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"}
        if csrf and self.csrf:
            h["X-AxF-CSRF"] = self.csrf
        req = urllib.request.Request(self.url + path, data=data, headers=h, method=method)
        try:
            with self.op.open(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def login(self, u, p):
        st, r = self.call("POST", "/api/login", {"username": u, "password": p}); assert st == 200, r; self.csrf = r["csrf"]; return r


def serve(fleet, read_only=False):
    srv = make_server(fleet, "127.0.0.1", 0, read_only)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def test_login_csrf_roles_and_pages():
    f, u, k = world(); srv, url = serve(f)
    c = Client(url)
    assert c.call("GET", "/api/info")[1]["needs_bootstrap"] is False
    assert c.call("GET", "/api/dashboard")[0] == 403                                             # not signed in
    assert c.call("POST", "/api/login", {"username": "mia", "password": "no"})[0] == 403
    c.login("mia", PW)
    assert c.call("GET", "/api/dashboard")[1]["robots"] == 5
    st, r = c.call("POST", "/api/groups", {"name": "g2", "kind": "development"}, csrf=False); assert st == 403 and "CSRF" in r["error"]
    assert c.call("POST", "/api/groups", {"name": "g2", "kind": "development"})[0] == 200
    assert c.call("GET", "/api/users")[0] == 403                                                 # a manager, not an admin
    assert c.call("POST", "/api/configs", {"name": "arm_cfg", "robot_type": "arm"})[0] == 200
    st, r = c.call("POST", "/api/versions", {"config": "arm_cfg", "payload": PAYLOAD, "notes": "server made version"}); vid = r["id"]
    assert c.call("GET", "/api/versions/" + vid)[1]["payload"] == PAYLOAD
    assert c.call("POST", "/api/versions/" + vid + "/promote", {"to": "released"})[0] == 409
    v = Client(url); v.login("vo", PW)
    assert v.call("GET", "/api/versions/" + vid)[0] == 403 and v.call("GET", "/api/versions")[1][0]["label"] == "arm_cfg v1"
    assert c.call("POST", "/api/logout")[0] == 200 and c.call("GET", "/api/me")[0] == 403
    html = urllib.request.urlopen(url + "/").read().decode(); assert "AxonFleet" in html and "app.js" in html
    js = urllib.request.urlopen(url + "/static/app.js").read().decode(); assert "PAGES.dashboard" in js
    assert c.call("GET", "/static/../service.py")[0] == 404 and c.call("GET", "/nope")[0] == 404
    srv.shutdown()


def test_two_hosts_sync_and_the_remote_one_is_read_only():
    d = tempfile.mkdtemp()
    a, u, k = world(os.path.join(d, "a.db"), "hostA"); b = Fleet(os.path.join(d, "b.db"), "hostB")
    sa, ua = serve(a); sb, ub = serve(b, read_only=True)
    for f, peer in ((a, ub), (b, ua)):
        f.store.set_meta("peer_url", peer); f.store.set_meta("sync_secret", "shared-secret")
    r = sync.sync_with(a, ub, "shared-secret"); assert r["pushed"] > 10 and r["pulled"] == 0
    c = Client(ub); c.login("mia", PW)                                                          # the same accounts on the remote host
    assert c.call("GET", "/api/dashboard")[1]["robots"] == 5
    st, r = c.call("POST", "/api/groups", {"name": "x", "kind": "development"}); assert st == 403 and "read-only" in r["error"]
    assert c.call("GET", "/api/me")[1]["role"] == "view"                                         # a manager is a viewer here
    a.create_config(u["ed"], "arm_cfg", "arm"); vid = a.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="documented for sync")
    assert sync.sync_with(b, ua, "shared-secret")["pulled"] == 2                                 # the remote pulls
    assert c.call("GET", "/api/versions/" + vid)[1]["label"] == "arm_cfg v1"
    raises(Exception, sync.sync_with, a, ub, "wrong-secret")
    bad = Fleet(":memory:", "evil"); bad.store.set_meta("sync_secret", "shared-secret")
    bad.store.append("evil", "user.created", {"username": "mallory", "salt": "s", "pw_hash": "h", "role": "admin"})
    sync.sync_with(bad, ua, "shared-secret")                                                      # a third node pushes a new admin...
    assert a.user("mallory").role == "admin"                                                      # ... which the protocol accepts: the secret IS the trust (see the architecture document)
    sa.shutdown(); sb.shutdown()


def test_agent_fetches_writes_reports_and_notices_drift():
    f, u, k = world(); srv, url = serve(f)
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="for the agent test")
    path = os.path.join(tempfile.mkdtemp(), "systems", "arm.json")
    assert agent.check_once(url, "A1", k["A1"], path) == "nothing assigned"
    f.deploy(u["ed"], vid, "robot", "A1")
    assert agent.check_once(url, "A1", k["A1"], path) == "applied arm_cfg v1" and json.load(open(path))["motors"][0]["id"] == "ML_001"
    assert f.robot_state("A1")["sync"] == "in_sync"
    assert agent.check_once(url, "A1", k["A1"], path) == "running arm_cfg v1"
    sys_ = json.load(open(path)); sys_["motors"][0]["limits"]["max_kp"] = 1.0; json.dump(sys_, open(path, "w"))      # someone edits the robot's file
    assert "drift: system.motors.ML_001.limits.max_kp" in agent.check_once(url, "A1", k["A1"], path)
    assert f.robot_state("A1")["sync"] == "drift"
    f.edit_version(u["ed"], vid, changed(fast=30.0))                                              # a new value from the fleet: the agent applies it over the drift
    assert agent.check_once(url, "A1", k["A1"], path) == "applied arm_cfg v1" and json.load(open(path))["motors"][0]["home"]["fast"] == 30.0
    raises(Exception, agent.check_once, url, "A1", "bad key", path)
    srv.shutdown()


def test_many_threads_read_while_robots_report():
    f, u, k = world(); srv, url = serve(f)
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="threads"); f.deploy(u["ed"], vid, "group", "development")
    errors = []
    def reporter():
        for i in range(60):
            try:
                f.robot_report("A1", k["A1"], vid, "h%d" % i, activity={"cycles": i})
            except Exception as e:
                errors.append(e)
    def reader():
        c = Client(url); c.login("vic", PW)
        for i in range(60):
            st, r = c.call("GET", "/api/dashboard")
            if st != 200:
                errors.append(r)
    ts = [threading.Thread(target=reporter) for _ in range(3)] + [threading.Thread(target=reader) for _ in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert errors == [], errors[:3]                                                                 # one connection, many threads: every read and write takes the lock
    srv.shutdown()


def test_axondrive_round_trip():
    here = os.path.dirname(os.path.abspath(__file__))
    sample = os.path.join(here, "arm_sample.json")
    json.dump({"version": 2, "robot": "torso_arm", "motors": [{"id": "ML_001", "type": "linear", "limits": {"max_kp": 55000.0}}, {"id": "MR_002", "type": "rotary"}], "couplings": {}}, open(sample, "w"))
    payload, rtype, stem = axondrive_io.load_file(sample)
    assert rtype == "torso_arm" and stem == "arm_sample" and payload["format"] == "axondrive.system/1"
    out = os.path.join(tempfile.mkdtemp(), "x", "arm.json"); axondrive_io.save_file(payload, out)
    assert json.load(open(out)) == json.load(open(sample))
    os.remove(sample)


if __name__ == "__main__":
    run(globals())
