"""Scan, import, push, live activity and alerts: the demo flow end to end on the loopback, with a simulated robot from demo/sim_robots.py."""
import importlib.util, json, os, socket, sys, tempfile, threading, time
from common import *
from axonfleet.server import make_server
from axonfleet import discovery

spec = importlib.util.spec_from_file_location("sim_robots", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo", "sim_robots.py"))
sim = importlib.util.module_from_spec(spec); spec.loader.exec_module(sim)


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
    rep = f.import_found(u["mia"], url, group="lab")
    assert rep == [{"id": "A2-901", "result": "imported", "config": "arm_rcm", "version": rep[0]["version"], "key_delivered": True}]
    assert bot.fleet.get("key") and bot.fleet["fleet_url"] == url                                   # the robot holds its key; nobody saw it
    r = {x["id"]: x for x in f.robots(u["vo"])}["A2-901"]
    assert r["groups"] == ["lab"] and r["endpoint"].startswith("http://127.0.0.1:") and r["simulator"] == 1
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
    # a robot that is not reachable when deployed to: a warning, not an error
    f.update_robot(u["mia"], "A2-901", endpoint="http://127.0.0.1:1")
    did2 = f.deploy(u["ed"], v["id"], "robot", "A2-901")
    assert f.deployment(u["vic"], did2)["robots"][0]["status"] == "unreachable" and any(a["key"].startswith("unreach:") for a in f.alerts(u["vo"]))
    # importing again: already there; a second scan with nothing heard says so
    assert f.import_found(u["mia"], url)[0]["result"] == "already in the fleet"
    assert f.scan(u["vo"], 0.2) == [] and raises(FleetError, f.import_found, u["mia"], url)
    srv.shutdown()


def test_hand_registered_robots_keep_the_agent_path_and_hide_the_key():
    f, u, k = world()
    assert f.store.q("SELECT * FROM robot_keys") == []                                             # keys of hand-registered robots are never kept
    assert "key" not in str(f.audit(u["vic"], kind="robot.registered"))


if __name__ == "__main__":
    run(globals())
