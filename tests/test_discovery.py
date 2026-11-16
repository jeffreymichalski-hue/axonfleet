"""Scan, import, push, live activity and alerts: the demo flow end to end on the loopback, with a simulated robot from demo/sim_robots.py."""
import importlib.util, json, os, socket, sys, tempfile, threading, time
from common import *
from axonfleet.server import make_server
from axonfleet import discovery

spec = importlib.util.spec_from_file_location("sim_robots", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo", "sim_robots.py"))
sim = importlib.util.module_from_spec(spec); spec.loader.exec_module(sim)


def bot_endpoint_of(f, rid):
    return f.store.one("SELECT endpoint FROM robots WHERE id=?", (rid,))["endpoint"]


def free_udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_scan_import_push_report_and_alerts():
    f, u, k = world(); f.scan_port = free_udp()
    srv = make_server(f, "127.0.0.1", 0); threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d" % srv.server_address[1]
    sim.HERE = tempfile.mkdtemp()
    cfg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo", "configs", "torso_arm_baseline.json")
    bot = sim.SimRobot("A2-901", cfg, 0, f.scan_port, "127.0.0.1", faults=False); bot.serve()
    # scan hears the beacon
    t = threading.Thread(target=lambda: [time.sleep(0.4), bot.beacon(), time.sleep(0.4), bot.beacon()]); t.start()
    found = f.scan(u["vo"], 1.5); t.join()
    assert [b["id"] for b in found] == ["A2-901"] and found[0]["known"] is False and found[0]["type"] == "torso_arm" and found[0]["motors"] == 3
    raises(Denied, f.import_found, u["ed"], url)                                                   # importing needs a manager
    rep = f.import_found(u["mia"], url, group="development")
    assert rep == [{"id": "A2-901", "result": "imported", "config": "arm_rcm", "version": rep[0]["version"], "key_delivered": True}]
    assert bot.fleet.get("key") and bot.fleet["fleet_url"] == url                                   # the robot holds its key; nobody saw it
    r = {x["id"]: x for x in f.robots(u["vo"])}["A2-901"]
    assert r["groups"] == ["development"] and r["endpoint"].startswith("http://127.0.0.1:") and r["simulator"] == 1
    v = f.version(u["vic"], rep[0]["version"]); assert v["state"] == "development" and v["payload"]["system"]["motors"][0]["id"] == "ML_001"
    assert f.scan.__self__ if False else [b["known"] for b in discovery.mark_known(f, f._last_scan)] == [True]
    # a deployment is pushed straight to the robot
    did = f.deploy(u["ed"], v["id"], "robot", "A2-901")
    assert f.deployment(u["vic"], did)["robots"][0]["status"] == "sent" and bot.fleet["assigned_version"] == v["id"]
    bot.report(); st = f.robot_state("A2-901")
    assert st["sync"] == "in_sync" and st["activity"]["motors"] == 3 and f.deployment(u["vic"], did)["robots"][0]["status"] == "applied"
    # live activity and alerts
    assert f.alerts(u["vo"]) == []
    bot.estop = True; bot.report()
    al = f.alerts(u["vo"]); assert [a["key"] for a in al] == ["estop:A2-901"] and al[0]["level"] == "alert"
    d = f.dashboard(u["vo"]); live = [x for x in d["live"] if x["id"] == "A2-901"][0]
    assert d["alert_counts"] == {"alert": 1, "warning": 0} and live["activity"]["estop"] is True and live["age_s"] <= 2
    raises(Denied, f.acknowledge, u["vo"], "estop:A2-901"); f.acknowledge(u["ed"], "estop:A2-901")
    al = f.alerts(u["vo"]); assert al[0]["acked"] and al[0]["acked_by"] == "ed" and f.dashboard(u["vo"])["alert_counts"]["alert"] == 0
    bot.estop = False; bot.report(); assert f.alerts(u["vo"]) == []
    sysd = bot.system(); sysd["motors"][0]["limits"]["max_kp"] = 1.0; json.dump(sysd, open(bot.cfg_path, "w")); bot.report()
    assert [a["key"] for a in f.alerts(u["vo"])] == ["drift:A2-901"]
    bot.last_test, bot.last_result = "t_R001", "FAIL"; bot.report()
    assert {a["key"] for a in f.alerts(u["vo"])} == {"drift:A2-901", "test:A2-901:t_R001"}
    f.STALE_S = -1; assert any(a["key"] == "stale:A2-901" for a in f.alerts(u["vo"])); f.STALE_S = 90
    # test results and session logs: the repository
    bot.run_test("FAIL"); bot.report()
    ts = f.tests(u["vic"]); assert len(ts) == 1 and ts[0]["outcome"] == "FAIL" and ts[0]["robot"] == "A2-901" and ts[0]["test_id"].endswith("_R001") and ts[0]["serial"] == "S/N A2-901"
    tr = f.test_result(u["vic"], ts[0]["id"]); assert tr["report"]["steps"][3]["status"] == "fail" and tr["monitor"]["ML_001"].startswith("t_s,actuator__position__fxp_rad,") and len(tr["monitor"]["ML_001"].split("\n")) == 2401
    bot.run_test("PASS"); bot.report(); ts = f.tests(u["vic"]); assert [t["outcome"] for t in ts] == ["PASS", "FAIL"]                      # newest first
    assert f.tests(u["vic"], robot="A1") == [] and len(f.tests(u["vic"], robot="A2-901")) == 2
    raises(Denied, f.tests, u["vo"])
    lg = f.logs(u["vic"]); assert lg and " PASS, report written" in lg[0]["line"] and lg[0]["robot"] == "A2-901" and lg[0]["session"] == bot.session        # newest first
    assert len(f.logs(u["vic"], text="report written")) >= 1 and f.logs(u["vic"], text="nonexistent word") == [] and f.logs(u["vic"], robot="A1") == []
    ss = f.sessions(u["vic"]); assert ss[0]["session"] == bot.session and ss[0]["lines"] >= 5 and ss[0]["uid"] == "L-001"
    assert [t["uid"] for t in ts] == ["T-002", "T-001"] and ts[0]["ended"] > ts[0]["started"]                                          # short sequential ids, newest first
    an = f.analyses(u["vic"]); assert len(an) == 2 and an[0]["motor"] == "ML_001" and an[0]["uid"] == "A-002-ML_001" and an[0]["test"] == ts[0]["id"]
    assert an[0]["log_uid"] == "L-001" and ts[0]["log_uid"] == "L-001" and ts[0]["motors"] == ["ML_001"]                                 # cross links
    assert len(ss[0]["tests"]) == 2 and ss[0]["tests"][0]["motors"] == ["ML_001"]
    assert f.test_result(u["vic"], ts[0]["id"])["log_uid"] == "L-001" and ts[0]["description"]
    assert f.analyses(u["vic"], robot="A1") == [] and raises(Denied, f.analyses, u["vo"])
    raises(Denied, f.logs, u["vo"])
    sr = f.search_logs(u["vic"], "t[LR_]*_R001 (PASS|FAIL)")
    assert len(sr) == 1 and sr[0]["session"] == bot.session and sr[0]["matches"] == 2 and sr[0]["uid"] == "L-001"
    full = [l["line"] for l in reversed(f.logs(u["vic"], session=bot.session, limit=5000))]
    assert " FAIL" in full[sr[0]["first_match"]]                                                    # the index of the first match, in order
    assert f.search_logs(u["vic"], "nothing like this") == [] and len(f.search_logs(u["vic"], "")) == 1
    raises(FleetError, f.search_logs, u["vic"], "([unclosed"); raises(Denied, f.search_logs, u["vo"], "x")
    # analysis and files from the shared filesystem
    root = tempfile.mkdtemp(); os.makedirs(os.path.join(root, "reports"))
    open(os.path.join(root, "reports", "r.txt"), "w").write("REPORT TEXT"); open(os.path.join(root, "reports", "r_monitor_ML_001.csv"), "w").write("t_s,a\n0,1\n")
    an = {"ML_001": {"samples": 2, "duration_s": 0.0025, "rate_hz": 400.0, "signals": {"a": {"label": "A", "unit": "x", "category": "Motion", "group": "Position", "min": 1, "max": 1, "mean": 1, "rms": 1, "std": 0, "p2p": 0, "n": 2}}, "tracking": {}}}
    fls = {"root": root, "report_txt": "reports/r.txt", "report_csv": "reports/missing.csv", "monitor": {"ML_001": "reports/r_monitor_ML_001.csv"}}
    rid = f.robot_test_result("A2-901", bot.fleet["key"], "s", {"test_id": "t_X", "outcome": "PASS", "steps": []}, {}, "r.csv", an, fls)["id"]
    tr = f.test_result(u["vic"], rid)
    assert tr["analysis"]["ML_001"]["signals"]["a"]["label"] == "A" and tr["files_local"]["report_txt"] is True and tr["files_local"]["report_csv"] is False and tr["files_local"]["monitor"]["ML_001"] is True
    assert f.robot_file(u["vic"], rid, "report_txt")[1] == "REPORT TEXT" and f.robot_file(u["vic"], rid, "monitor", "ML_001")[1].startswith("t_s,a")
    raises(NotFound, f.robot_file, u["vic"], rid, "report_csv"); raises(NotFound, f.robot_file, u["vic"], rid, "monitor", "nope"); raises(Denied, f.robot_file, u["vo"], rid, "report_txt")
    evil = dict(fls, report_txt="../../../etc/passwd"); rid2 = f.robot_test_result("A2-901", bot.fleet["key"], "s", {"test_id": "t_X"}, {}, "", {}, evil)["id"]
    raises(NotFound, f.robot_file, u["vic"], rid2, "report_txt")                                   # never outside the recorded root
    raises(FleetError, f.robot_test_result, "A2-901", bot.fleet["key"], "s", {"no": "test id"})
    raises(Denied, f.robot_test_result, "A2-901", "bad key", "s", {"test_id": "x"})
    # a robot that is not reachable when deployed to: a warning, not an error
    f.update_robot(u["mia"], "A2-901", endpoint="http://127.0.0.1:1")
    did2 = f.deploy(u["ed"], v["id"], "robot", "A2-901")
    assert f.deployment(u["vic"], did2)["robots"][0]["status"] == "unreachable" and any(a["key"].startswith("unreach:") for a in f.alerts(u["vo"]))
    # importing again: the robot forgot its key (fleet.json deleted): the key is delivered again, and the type is filled in when it was unknown
    f.update_robot(u["mia"], "A2-901", endpoint=bot_endpoint_of(f, "A2-901")); bot.fleet = {}
    assert f.import_found(u["mia"], url)[0]["result"] == "already in the fleet: key delivered again" and bot.fleet["key"]
    assert f.robots(u["vo"])[0]["id"] == "A1"
    f.store.append("mia", "robot.updated", {"id": "A2-901", "type": "unknown"}); f.import_found(u["mia"], url)
    assert {r["id"]: r["type"] for r in f.robots(u["vo"])}["A2-901"] == "torso_arm"
    assert f.import_found(u["mia"], url, ids=["A1"]) == []                                       # A1 was not heard
    assert f.scan(u["vo"], 0.2) == [] and raises(FleetError, f.import_found, u["mia"], url)
    srv.shutdown()


def test_admin_admin_is_allowed_for_the_first_login_and_warned_about():
    from axonfleet.service import Fleet
    f = Fleet(":memory:"); root = f.bootstrap_admin("admin", "admin")
    assert f.login("admin", "admin").role == "admin" and f.default_login_in_use() and f.warnings_for_admin()
    raises(FleetError, f.create_user, root, "bob", "admin", "view")                                 # only the first login may be that short
    f.change_password(root, "admin", "a-long-password"); assert not f.default_login_in_use() and f.warnings_for_admin() == []


def test_dashboard_fleets_and_per_user_settings():
    f, u, k = world()
    f.rename_group(u["mia"], "development", "dev-bench")                                           # a rename keeps members and deployments
    assert {g["name"]: g["members"] for g in f.groups(u["vo"])}["dev-bench"] == ["A1"]
    raises(Conflict, f.rename_group, u["mia"], "testing", "dev-bench"); raises(Denied, f.rename_group, u["ed"], "testing", "x")
    f.rename_group(u["mia"], "dev-bench", "development")
    d = {x["name"]: x for x in f.dashboard(u["vo"])["fleets"]}
    assert d["development"]["total"] == 1 and d["development"]["by_type"] == {"arm": 1} and d["testing"]["total"] == 1 and d["prod"]["by_type"] == {"arm": 2, "wheelbase": 1} and "not in a group" not in d
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD); f.deploy(u["ed"], vid, "group", "development")
    d = {x["name"]: x for x in f.dashboard(u["vo"])["fleets"]}
    assert d["development"]["running"] == [{"label": "arm_cfg v1", "state": "development", "robots": 1}] and d["prod"]["unassigned"] == 3     # what each group runs
    f.update_group(u["mia"], "testing", description="canary test robots"); assert {x["name"]: x for x in f.dashboard(u["vo"])["fleets"]}["testing"]["description"] == "canary test robots"
    f.update_group(u["mia"], "prod", kind="other"); assert {g["name"]: g["kind"] for g in f.groups(u["vo"])}["prod"] == "other"; f.update_group(u["mia"], "prod", kind="production")
    raises(FleetError, f.update_group, u["mia"], "prod", kind="nonsense"); raises(Denied, f.update_group, u["ed"], "prod", description="x")
    assert f.prefs(u["vo"]) == {"dashboard": "summary"}
    f.set_pref(u["vo"], "dashboard", "detail"); assert f.prefs(u["vo"])["dashboard"] == "detail" and f.prefs(u["ed"])["dashboard"] == "summary"      # per user
    raises(FleetError, f.set_pref, u["vo"], "dashboard", "huge"); raises(FleetError, f.set_pref, u["vo"], "nope", "x")


def test_hand_registered_robots_keep_the_agent_path_and_hide_the_key():
    f, u, k = world()
    assert f.store.q("SELECT * FROM robot_keys") == []                                             # keys of hand-registered robots are never kept
    assert "key" not in str(f.audit(u["vic"], kind="robot.registered"))


if __name__ == "__main__":
    run(globals())
