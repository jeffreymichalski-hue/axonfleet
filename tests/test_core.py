"""Roles, lifecycle, deployment policy and the robot protocol of the fleet service."""
from common import *
from axonfleet.diffing import diff, flatten, payload_hash


def test_roles_are_ordered_and_each_level_adds_rights():
    assert auth.ROLES == ("view_only", "view", "limited_edit", "manager", "admin")
    need = lambda a: auth.PERMISSIONS[a]
    assert not auth.can("view_only", "versions.read") and auth.can("view", "versions.read") and not auth.can("view", "versions.create")
    assert auth.can("limited_edit", "versions.create") and not auth.can("limited_edit", "versions.release") and auth.can("manager", "versions.release")
    assert not auth.can("manager", "users.manage") and auth.can("admin", "users.manage") and not auth.can("nobody", "audit.view")
    for r in auth.ROLES:                                                                          # a higher level keeps everything a lower one has
        for lower in auth.ROLES[:auth.ROLES.index(r)]:
            assert set(auth.permissions_of(lower)) <= set(auth.permissions_of(r))


def test_view_only_sees_the_fleet_but_not_the_parameters():
    f, u, k = world()
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD)
    assert len(f.robots(u["vo"])) == 5 and f.versions(u["vo"]) and f.dashboard(u["vo"])["robots"] == 5
    raises(Denied, f.version, u["vo"], vid); raises(Denied, f.audit, u["vo"]); raises(Denied, f.diff, u["vo"], vid, vid)
    assert f.version(u["vic"], vid)["payload"] == PAYLOAD and f.audit(u["vic"])
    raises(Denied, f.create_version, u["vic"], "arm_cfg", PAYLOAD)                                # "view" cannot edit
    raises(Denied, f.users, u["mia"])                                                             # managers do not manage users


def test_login_lockout_disabled_users_and_the_last_admin():
    f, u, k = world()
    raises(Denied, f.login, "mia", "wrong password")
    raises(Denied, f.login, "nobody", "whatever1")
    for _ in range(5):
        raises(FleetError, f.login, "ed", "bad password")
    raises(Locked, f.login, "ed", PW)                                                              # locked even for the right password
    f.set_active(u["root"], "vic", False); raises(Denied, f.login, "vic", PW)
    raises(Conflict, f.set_role, u["root"], "root", "manager")                                     # the last administrator stays one
    raises(Conflict, f.set_active, u["root"], "root", False)
    f.create_user(u["root"], "root2", PW, "admin"); f.set_role(u["root"], "root", "manager")
    raises(FleetError, f.create_user, u["root"], "weak", "short", "view")
    raises(Conflict, f.bootstrap_admin, "x", PW)


def test_development_is_free_and_documentation_is_optional():
    f, u, k = world()
    f.create_config(u["ed"], "arm_cfg", "arm")
    vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD)                                            # no notes, no review
    f.edit_version(u["ed"], vid, changed()); f.edit_version(u["ed"], vid, changed(kp=61000.0), notes="try a stiffer arm")
    v = f.version(u["ed"], vid)
    assert v["state"] == "development" and v["number"] == 1 and v["payload"]["system"]["motors"][0]["limits"]["max_kp"] == 61000.0
    assert f.fork_version(u["ed"], vid) != vid and f.version(u["ed"], f.fork_version(u["ed"], vid))["number"] == 3
    assert diff(PAYLOAD, changed()) == [{"path": "system.motors.ML_001.limits.max_kp", "old": 55000.0, "new": 60000.0, "kind": "changed"}]
    raises(FleetError, f.edit_version, u["ed"], vid, ["not", "an", "object"])


def candidate(f, u, notes="stiffer arm for payload tests"):
    f.create_config(u["ed"], "arm_cfg", "arm")
    vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD, notes=notes)
    f.promote(u["mia"], vid, "candidate")
    return vid


def test_a_candidate_changes_only_by_documented_reviewed_approved_requests():
    f, u, k = world()
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD)
    raises(FleetError, f.promote, u["mia"], vid, "candidate")                                      # undocumented: refused
    raises(Denied, f.promote, u["ed"], vid, "candidate")                                           # and only a manager promotes
    f.edit_version(u["ed"], vid, PAYLOAD, notes="stiffer arm for payload tests"); f.promote(u["mia"], vid, "candidate")
    assert "change request" in raises(Conflict, f.edit_version, u["ed"], vid, changed())            # no direct edits any more
    raises(FleetError, f.request_change, u["ed"], vid, changed(), "kp", "")                        # undocumented request
    raises(FleetError, f.request_change, u["ed"], vid, PAYLOAD, "no change at all", "the same payload as before")
    cid = f.request_change(u["ed"], vid, changed(), "raise kp", "the arm sags 3 mm under the 5 kg test load")
    assert f.change_diff(u["vic"], cid)[0]["new"] == 60000.0 and f.version(u["vic"], vid)["payload"] == PAYLOAD      # proposed, not applied
    raises(Denied, f.review_change, u["ed"], cid, "approve")                                       # editors do not review
    raises(Conflict, f.promote, u["max"], vid, "released", "release notes", "")                    # open change: not releasable
    cid2 = f.request_change(u["mia"], vid, changed(kp=1.0), "wrong value", "this one is a mistake to reject")
    raises(Denied, f.review_change, u["mia"], cid2, "approve")                                     # not by its own author
    raises(FleetError, f.review_change, u["max"], cid2, "reject")                                  # a rejection says why
    f.review_change(u["max"], cid2, "reject", "kp of 1 is not a stiffer arm")
    f.review_change(u["mia"], cid, "approve", "checked against the load test")
    assert f.version(u["vic"], vid)["payload"] == changed()
    assert {c["id"]: c["status"] for c in f.changes(u["vic"])} == {cid: "approved", cid2: "rejected"}
    raises(Conflict, f.review_change, u["max"], cid, "approve")                                    # decided once


def test_release_needs_a_canary_a_second_person_and_makes_the_version_read_only():
    f, u, k = world()
    vid = candidate(f, u)
    raises(Conflict, f.promote, u["max"], vid, "released", "first release")                         # no canary yet
    raises(Conflict, f.deploy, u["mia"], vid, "fleet")                                             # a candidate never goes fleet-wide
    raises(Conflict, f.deploy, u["mia"], vid, "group", "prod")
    d = f.deploy(u["mia"], vid, "group", "testing", note="testing run")
    raises(Conflict, f.promote, u["max"], vid, "released", "first release")                         # deployed but not yet applied
    key = k["A2"]; a = f.robot_assignment("A2", key)
    f.robot_report("A2", key, a["version"], a["payload_hash"])                                     # the canary robot applies it
    assert f.deployment(u["vic"], d)["robots"][0]["status"] == "applied"
    raises(Denied, f.promote, u["ed"], vid, "released", "first release")
    f.promote(u["max"], vid, "released", "first release")
    assert f.version(u["vic"], vid)["state"] == "released" and f.version(u["vic"], vid)["decided_by"] == "max"
    assert "read-only" in raises(Conflict, f.edit_version, u["ed"], vid, changed())
    raises(Conflict, f.request_change, u["ed"], vid, changed(), "late tweak", "a released version cannot be tweaked")
    nv = f.fork_version(u["ed"], vid)                                                              # the way forward
    assert f.version(u["ed"], nv)["state"] == "development" and f.version(u["ed"], nv)["parent"] == vid
    raises(Conflict, f.promote, u["mia"], vid, "candidate")                                         # no way back
    f.promote(u["max"], vid, "retired", "superseded by v2"); raises(Conflict, f.deploy, u["mia"], vid, "group", "testing")


def test_the_author_cannot_release_alone_and_only_an_admin_overrides_with_a_reason():
    f, u, k = world()
    f.create_config(u["mia"], "arm_cfg", "arm"); vid = f.create_version(u["mia"], "arm_cfg", PAYLOAD, notes="documented by mia for review")
    f.promote(u["max"], vid, "candidate"); f.deploy(u["mia"], vid, "robot", "A2")
    a = f.robot_assignment("A2", k["A2"]); f.robot_report("A2", k["A2"], a["version"], a["payload_hash"])
    raises(Denied, f.promote, u["mia"], vid, "released", "my own release")
    raises(Denied, f.promote, u["mia"], vid, "released", "my own release", "I am a manager and need it now")     # managers have no override
    f.promote(u["max"], vid, "released", "released by a second person")                                          # the normal way
    # an admin's own version: released by the admin alone only with an override that says why
    f.create_config(u["root"], "arm_b", "arm"); v2 = f.create_version(u["root"], "arm_b", PAYLOAD, notes="documented by the admin")
    f.promote(u["mia"], v2, "candidate"); f.deploy(u["mia"], v2, "robot", "A2")
    a = f.robot_assignment("A2", k["A2"]); f.robot_report("A2", k["A2"], a["version"], a["payload_hash"])
    raises(Denied, f.promote, u["root"], v2, "released", "my own release")
    raises(Denied, f.promote, u["root"], v2, "released", "my own release", "short")
    f.promote(u["root"], v2, "released", "customer demo", "customer demo on Friday and the second approver is on leave")
    ev = f.audit(u["vic"], kind="version.state_changed")[0]
    assert "two-person override" in ev["payload"]["reason"] and ev["actor"] == "root"
    f2, u2, k2 = world(); v3 = candidate(f2, u2)                                                 # the testing rule has the same override
    raises(Conflict, f2.promote, u2["root"], v3, "released", "no canary", "short")
    f2.promote(u2["root"], v3, "released", "emergency fix", "field robots are down and the canary robot is in repair")
    assert "[override:" in f2.audit(u2["vic"], kind="version.state_changed")[0]["payload"]["reason"]
    f3, u3, k3 = world(); v4 = candidate(f3, u3)
    f3.set_policy(u3["root"], False); f3.promote(u3["max"], v4, "released", "policy switched off by admin")
    raises(Denied, f3.set_policy, u3["mia"], True)


def test_deployment_rules_by_state_group_and_type():
    f, u, k = world()
    f.create_config(u["ed"], "arm_cfg", "arm"); dev = f.create_version(u["ed"], "arm_cfg", PAYLOAD)
    raises(Conflict, f.deploy, u["ed"], dev, "group", "testing")                                    # development: lab only
    raises(Conflict, f.deploy, u["ed"], dev, "fleet")
    raises(Conflict, f.deploy, u["ed"], dev, "robot", "A3")                                       # A3 is in the production group only
    d = f.deploy(u["ed"], dev, "group", "development"); assert [r["robot"] for r in f.deployment(u["vic"], d)["robots"]] == ["A1"]
    f.deploy(u["ed"], dev, "robot", "A1")                                                          # a robot in the development group
    f.edit_version(u["ed"], dev, PAYLOAD, notes="documented enough to promote"); f.promote(u["mia"], dev, "candidate")
    raises(Denied, f.deploy, u["ed"], dev, "group", "testing")                                      # editors deploy development versions only
    f.deploy(u["mia"], dev, "robot", "A2")                                                         # a robot in the testing group
    raises(Conflict, f.deploy, u["mia"], dev, "robot", "W1")                                       # wrong type and in no such group
    f.deploy(u["mia"], dev, "group", "testing")
    # a released version goes anywhere, skipping robots of another type
    rel = f.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="a second documented version"); f.promote(u["mia"], rel, "candidate")
    f.deploy(u["mia"], rel, "group", "testing"); a = f.robot_assignment("A2", k["A2"]); f.robot_report("A2", k["A2"], a["version"], a["payload_hash"])
    f.promote(u["max"], rel, "released", "released after the testing run")
    d = f.deploy(u["mia"], rel, "fleet"); dep = f.deployment(u["vic"], d)
    assert [r["robot"] for r in dep["robots"]] == ["A1", "A2", "A3", "A4"] and "skipped 1 robot(s) of other types" in dep["note"]
    raises(Conflict, f.deploy, u["mia"], rel, "robot", "W1")
    raises(NotFound, f.deploy, u["mia"], rel, "group", "nowhere")


def test_robot_protocol_sync_states_and_drift():
    f, u, k = world()
    vid = candidate(f, u)
    raises(Denied, f.robot_assignment, "A2", "wrong key"); raises(Denied, f.robot_assignment, "ZZ", k["A2"])
    assert f.robot_assignment("A2", k["A2"]) is None and f.robots(u["vo"])[1]["sync"] == "unassigned"
    f.deploy(u["mia"], vid, "group", "testing")
    st = lambda: {r["id"]: r for r in f.robots(u["vo"])}["A2"]
    assert st()["sync"] == "no_report" and st()["assigned"]["label"] == "arm_cfg v1"
    a = f.robot_assignment("A2", k["A2"]); assert a["payload"] == PAYLOAD and a["state"] == "candidate"
    f.robot_report("A2", k["A2"], vid, a["payload_hash"]); assert st()["sync"] == "in_sync" and st()["reported"]["label"] == "arm_cfg v1"
    f.robot_report("A2", k["A2"], vid, "0" * 64, drift=["system.motors.ML_001.limits.max_kp"]); assert st()["sync"] == "drift" and st()["drift"]
    f.robot_report("A2", k["A2"], vid, a["payload_hash"])
    cid = f.request_change(u["ed"], vid, changed(), "raise kp", "the arm sags 3 mm under the 5 kg test load"); f.review_change(u["max"], cid, "approve")
    assert st()["sync"] == "update_pending"                                                        # the version moved on; the robot has not caught up
    a2 = f.robot_assignment("A2", k["A2"]); assert a2["payload"] == changed()
    f.robot_report("A2", k["A2"], vid, a2["payload_hash"]); assert st()["sync"] == "in_sync"
    f.robot_report("A2", k["A2"], vid, "x", status="failed")
    assert f.dashboard(u["vo"])["sync"]["unassigned"] == 4


def test_audit_trail_hides_secrets_and_is_complete():
    f, u, k = world()
    vid = candidate(f, u)
    log = f.audit(u["vic"], limit=1000)
    text = str(log)
    assert "pw_hash" not in text and "key_hash" not in text and "salt" not in text and "55000" not in text          # no secrets, no payloads
    types = [e["type"] for e in log]
    assert "user.created" in types and "version.state_changed" in types and "robot.registered" in types
    assert all(e["actor"] for e in log) and f.store.verify_chain() == []


def test_groups_can_be_renamed_and_old_kinds_replay_as_new_ones():
    f, u, k = world()
    f.store.append("x", "group.created", {"name": "oldlab", "kind": "lab"}); f.store.append("x", "group.created", {"name": "oldcan", "kind": "canary"})
    f.store.rebuild()
    assert {g["name"]: g["kind"] for g in f.groups(u["vo"])}["oldlab"] == "development" and {g["name"]: g["kind"] for g in f.groups(u["vo"])}["oldcan"] == "testing"
    f.create_config(u["ed"], "arm_cfg", "arm"); dev = f.create_version(u["ed"], "arm_cfg", PAYLOAD); d = f.deploy(u["ed"], dev, "group", "development")
    f.rename_group(u["mia"], "development", "dev-bench")
    gs = {g["name"]: g for g in f.groups(u["vo"])}
    assert "development" not in gs and gs["dev-bench"]["members"] == ["A1"] and f.deployments(u["vic"])[0]["target_name"] == "dev-bench"
    raises(Conflict, f.rename_group, u["mia"], "dev-bench", "testing"); raises(NotFound, f.rename_group, u["mia"], "nope", "x"); raises(Denied, f.rename_group, u["ed"], "dev-bench", "y")
    f.store.rebuild(); assert "dev-bench" in {g["name"] for g in f.groups(u["vo"])}                             # the rename is an event: it survives a replay


def test_groups_can_be_renamed_and_members_follow():
    f, u, k = world()
    raises(Denied, f.rename_group, u["ed"], "development", "dev")
    raises(Conflict, f.rename_group, u["mia"], "development", "testing"); raises(NotFound, f.rename_group, u["mia"], "nope", "x")
    f.rename_group(u["mia"], "development", "bench")
    g = {x["name"]: x for x in f.groups(u["vo"])}
    assert "development" not in g and g["bench"]["kind"] == "development" and g["bench"]["members"] == ["A1"]
    f.create_config(u["ed"], "arm_cfg", "arm"); dev = f.create_version(u["ed"], "arm_cfg", PAYLOAD)
    f.deploy(u["ed"], dev, "group", "bench")                                                        # the renamed group still carries its kind's rights
    f.store.rebuild(); assert "bench" in {x["name"] for x in f.groups(u["vo"])}                     # and the rename survives a replay


def test_names_are_validated():
    f, u, k = world()
    for bad in ("", "../x", "a b", "-x", "x" * 49, "x;DROP"):
        raises(FleetError, f.create_config, u["ed"], bad, "arm")
    raises(FleetError, f.create_group, u["mia"], "g", "nonsense-kind")
    raises(Conflict, f.register_robot, u["mia"], "A1", "arm")
    raises(Denied, f.register_robot, u["ed"], "Z9", "arm")


if __name__ == "__main__":
    run(globals())
