"""Two nodes keep each other up to date: the event log, its hash chain, convergence and the conflicts a late event can cause."""
import json
from common import *
from axonfleet.db import TABLES, event_hash
from axonfleet.service import Fleet


def snapshot(f):
    return {t: f.store.q("SELECT * FROM %s ORDER BY 1, 2" % t) for t in TABLES}


def exchange(a, b):
    for _ in range(2):
        b.store.ingest(a.store.since(b.store.heads())); a.store.ingest(b.store.since(a.store.heads()))


def two_nodes():
    a, u, k = world(":memory:", "nodeA")
    b = Fleet(":memory:", "nodeB")
    exchange(a, b)
    return a, b, u, k


def test_a_new_node_catches_up_and_both_hold_the_same_state():
    a, b, u, k = two_nodes()
    assert b.login("mia", PW).role == "manager" and len(b.robots(u["vo"])) == 5 and snapshot(a) == snapshot(b)       # accounts replicate too
    assert a.store.heads() == b.store.heads() and b.store.verify_chain() == []
    a.create_config(u["ed"], "arm_cfg", "arm"); exchange(a, b)
    assert [c["name"] for c in b.configs(u["vo"])] == ["arm_cfg"]


def test_work_done_on_both_sides_at_once_merges_without_losing_either():
    a, b, u, k = two_nodes()
    a.create_config(u["ed"], "arm_cfg", "arm"); exchange(a, b)
    va = a.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="made on the local node")              # the same moment, two nodes
    vb = b.create_version(u["ed"], "arm_cfg", changed(), notes="made on the web host")
    b.edit_version(u["ed"], vb, changed(kp=70000.0)); a.edit_version(u["ed"], va, changed(fast=30.0))
    exchange(a, b)
    sa, sb = snapshot(a), snapshot(b)
    assert sa == sb and sorted(v["number"] for v in sa["versions"]) == [1, 2] and {v["id"] for v in sa["versions"]} == {va, vb}   # both versions, numbered alike
    p = {v["id"]: json.loads(v["payload"]) for v in sa["versions"]}
    assert p[va]["system"]["motors"][0]["home"]["fast"] == 30.0 and p[vb]["system"]["motors"][0]["limits"]["max_kp"] == 70000.0
    for f in (a, b):                                                                               # replaying from nothing gives what each node holds
        before = snapshot(f); f.store.rebuild(); assert snapshot(f) == before and f.store.verify_chain() == []


def test_a_late_approval_after_a_release_is_recorded_as_a_conflict_not_applied():
    a, b, u, k = two_nodes()
    a.create_config(u["ed"], "arm_cfg", "arm"); vid = a.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="documented for the release run")
    a.promote(u["mia"], vid, "candidate"); a.deploy(u["mia"], vid, "robot", "A2")
    asg = a.robot_assignment("A2", k["A2"]); a.robot_report("A2", k["A2"], vid, asg["payload_hash"])
    exchange(a, b)
    a.promote(u["max"], vid, "released", "released on the local node")                              # offline from each other from here
    for i in range(6):
        b.create_group(u["mia"], "extra%d" % i, "other")                                           # the web host's clock runs ahead
    cid = b.request_change(u["ed"], vid, changed(), "raise kp", "the arm sags 3 mm under the 5 kg test load")
    b.review_change(u["max"], cid, "approve", "looks right")                                       # still a candidate as far as b knows
    assert b.version(u["vic"], vid)["payload"] == changed()
    exchange(a, b)
    for f in (a, b):
        v = f.version(u["vic"], vid)
        assert v["state"] == "released" and v["payload"] == PAYLOAD                                # the release stands, unchanged
        cs = f.conflicts(u["vic"])
        assert len(cs) == 1 and "no longer a candidate" in cs[0]["reason"] and cs[0]["actor"] == "max"
        assert [c["status"] for c in f.changes(u["vic"])] == ["open"]
    assert snapshot(a) == snapshot(b)


def test_an_edit_that_arrives_for_a_released_version_is_refused_by_the_replay():
    a, b, u, k = two_nodes()
    a.create_config(u["ed"], "arm_cfg", "arm"); vid = a.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="documented for the release run")
    exchange(a, b)
    for i in range(6):
        b.create_group(u["mia"], "extra%d" % i, "other")
    b.edit_version(u["ed"], vid, changed(kp=1.0))                                                  # a direct edit of a development version, on b
    a.promote(u["mia"], vid, "candidate"); a.deploy(u["mia"], vid, "robot", "A2")
    asg = a.robot_assignment("A2", k["A2"]); a.robot_report("A2", k["A2"], vid, asg["payload_hash"]); a.promote(u["max"], vid, "released", "released locally")
    exchange(a, b)
    for f in (a, b):
        assert f.version(u["vic"], vid)["state"] == "released" and f.version(u["vic"], vid)["payload"] == PAYLOAD and len(f.conflicts(u["vic"])) == 1
    assert snapshot(a) == snapshot(b)


def test_forged_gapped_and_replayed_events_are_not_taken():
    a, u, k = world(":memory:", "nodeA")
    evs = a.store.since({})
    b = Fleet(":memory:", "nodeB")
    bad = json.loads(json.dumps(evs)); bad[3]["payload"]["role"] = "admin"; bad[3]["payload"]["username"] = bad[3]["payload"].get("username", "x")
    r = b.store.ingest(bad)
    assert r["rejected"] >= 1 and r["new"] == 3 and b.store.verify_chain() == []                   # the forged one and everything after it from that origin
    c = Fleet(":memory:", "nodeC")
    gap = evs[:2] + evs[3:]
    r = c.store.ingest(gap); assert r["new"] == 2 and r["rejected"] >= 1                           # a missing event: nothing after the gap
    d = Fleet(":memory:", "nodeD")
    assert d.store.ingest(evs)["new"] == len(evs) and d.store.ingest(evs) == {"new": 0, "rejected": 0, "duplicate": len(evs)}
    assert d.store.ingest(d.store.since({})) == {"new": 0, "rejected": 0, "duplicate": len(evs)}
    rewritten = json.loads(json.dumps(evs[:1])); rewritten[0]["actor"] = "someone"                    # a rewritten history
    assert Fleet(":memory:", "nodeE").store.ingest(rewritten)["rejected"] == 1


def test_the_chain_check_finds_an_edit_made_straight_in_the_database():
    import os, tempfile
    path = os.path.join(tempfile.mkdtemp(), "fleet.db")
    f, u, k = world(path, "nodeA")
    assert f.store.verify_chain() == []
    f.store.conn.execute("UPDATE events SET actor='mallory' WHERE id='nodeA:4'")
    assert any("nodeA:4" in p for p in f.store.verify_chain())
    f.store.conn.execute("DROP TABLE logs")                                                       # a database from an older version lacks a table
    g = Fleet(path)                                                                               # reopened: same node, same history, projection replayed
    assert g.store.one("SELECT COUNT(*) AS n FROM logs")["n"] == 0
    g.store.set_meta("projection_version", "0.0.0"); g.store.conn.execute("UPDATE groups SET kind='lab' WHERE name='development'")
    h = Fleet(path)                                                                               # opened by a newer version: replayed, so old kind names are mapped
    assert h.store.one("SELECT kind FROM groups WHERE name='development'")["kind"] == "development"
    assert g.node_id == "nodeA" and len(g.robots(u["vo"])) == 5
    raises(ValueError, Fleet, path, "someone-else")



def test_many_threads_read_and_write_one_store_at_once():
    import threading
    f, u, k = world()
    errors = []
    def reader():
        try:
            for _ in range(150):
                f.dashboard(u["vo"]); f.robots(u["vo"])
        except Exception as e:
            errors.append(e)
    def writer():
        try:
            for i in range(150):
                f.robot_report("A1", k["A1"], None, "h%d" % i, [], "ok", {"cycles": i})
        except Exception as e:
            errors.append(e)
    ts = [threading.Thread(target=reader) for _ in range(4)] + [threading.Thread(target=writer) for _ in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert errors == [], errors[:3]


if __name__ == "__main__":
    run(globals())
