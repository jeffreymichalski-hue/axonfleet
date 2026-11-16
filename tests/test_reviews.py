"""One group per robot, the development -> testing -> production ladder with reviews, review completion rules, reviewers and authority."""
from common import *


def test_one_group_and_the_ladder():
    f, u, k = world()
    groups = lambda r: {x["id"]: x["groups"] for x in f.robots(u["vo"])}[r]
    assert groups("A1") == ["development"] and groups("A3") == ["prod"]
    assert f.add_member(u["mia"], "development", "A3") is None and groups("A3") == ["development"]              # a step back applies at once, and leaves prod
    raises(Conflict, f.add_member, u["mia"], "prod", "A3")                                                      # development -> production: never directly
    rid = f.add_member(u["mia"], "testing", "A3")                                                                # development -> testing: a review
    assert rid and groups("A3") == ["development"]                                                               # nothing moves until the review passes
    r = f.review(u["vic"], rid); assert r["kind"] == "robot_move" and r["status"] == "pending" and r["needs"] == 3 and r["data"]["to_kind"] == "testing"
    raises(Conflict, f.add_member, u["mia"], "testing", "A3")                                                     # one pending move per robot
    assert f.add_member(u["mia"], "development", "A3") is None                                                   # same group: nothing to do


def test_review_completion_rules_and_authority():
    f, u, k = world()
    f.set_authority(u["root"], "max", 3); f.set_authority(u["root"], "vic", 4, "Release manager")
    assert f.add_member(u["mia"], "development", "A3") is None                                                   # prod -> development: a step back, at once
    rid = f.add_member(u["mia"], "testing", "A3")
    raises(Denied, f.complete_review, u["mia"], rid, "t", "d", "PASS", approved=True)                            # not by the requester
    own = f.request_move(u["root"], ["A1"], "testing"); f.complete_review(u["root"], own, "admin test", "admin reviews own request", "PASS", approved=True)   # except an admin
    assert f.review(u["vic"], own)["result"] == "PASS" and {x["id"]: x["groups"] for x in f.robots(u["vo"])}["A1"] == ["testing"]
    f.add_member(u["mia"], "development", "A1")
    raises(Denied, f.complete_review, u["ed"], rid, "t", "d", "PASS", approved=True)                             # authority 2 cannot design-approve
    e = raises(FleetError, f.complete_review, u["max"], rid, "", "", "", approved=False)
    assert "title" in e and "description" in e and "result" in e and "approved" in e and "pending" in e
    raises(FleetError, f.complete_review, u["max"], rid, "Move A3", "Checked the bench", "FAIL", "", approved=True)   # FAIL needs a reason
    raises(FleetError, f.complete_review, u["max"], rid, "Move A3", "Checked the bench", "PASS", "", approved=False)  # not approved: pending
    assert f.review(u["vic"], rid)["status"] == "pending"
    f.complete_review(u["max"], rid, "Move A3 to testing", "Bench tests passed, cabling checked", "PASS", approved=True)
    r = f.review(u["vic"], rid); assert r["status"] == "complete" and r["result"] == "PASS" and r["reason"] == "review accepted" and r["reviewer"] == "max" and r["review_date"]
    assert {x["id"]: x["groups"] for x in f.robots(u["vo"])}["A3"] == ["testing"]
    raises(Conflict, f.complete_review, u["max"], rid, "x", "y", "PASS", approved=True)                          # once
    # testing -> production needs authority 4
    rid2 = f.add_member(u["mia"], "prod", "A3"); assert f.review(u["vic"], rid2)["needs"] == 4
    raises(Denied, f.complete_review, u["max"], rid2, "t", "d", "PASS", approved=True)
    f.complete_review(u["vic"], rid2, "Release A3", "Soak test done", "FAIL", "two motors drifted during soak", approved=True)
    assert f.review(u["vic"], rid2)["result"] == "FAIL" and {x["id"]: x["groups"] for x in f.robots(u["vo"])}["A3"] == ["testing"]   # a FAIL moves nothing
    assert f.review_counts() == {"PASS": 2, "FAIL": 1, "pending": 0}                                             # the admin's own review counted too
    assert f.dashboard(u["vo"])["reviews"]["FAIL"] == 1


def test_config_change_requests_are_reviews_too():
    f, u, k = world()
    f.create_config(u["ed"], "arm_cfg", "arm"); vid = f.create_version(u["ed"], "arm_cfg", PAYLOAD, notes="documented for review")
    f.promote(u["mia"], vid, "candidate")
    cid = f.request_change(u["ed"], vid, changed(), "raise kp", "the arm sags under load")
    rs = f.reviews(u["vic"], "pending"); assert [r["id"] for r in rs] == ["R-" + cid] and rs[0]["kind"] == "config_change" and rs[0]["title"] == "raise kp"
    r = f.review(u["vic"], "R-" + cid); assert r["change"]["version_label"] == "arm_cfg v1" and r["change"]["diff"][0]["new"] == 60000.0
    f.complete_review(u["mia"], "R-" + cid, "raise kp", "the arm sags under load; checked", "PASS", approved=True)
    assert f.version(u["vic"], vid)["payload"] == changed() and f.changes(u["vic"])[0]["status"] == "approved"      # the change is applied through the review
    cid2 = f.request_change(u["ed"], vid, changed(kp=1.0), "wrong", "a mistake to reject")
    f.review_change(u["mia"], cid2, "reject", "kp of 1 is not stiffer")                                            # the old path still completes the review row
    assert f.review(u["vic"], "R-" + cid2)["result"] == "FAIL" and f.review(u["vic"], "R-" + cid2)["reason"] == "kp of 1 is not stiffer"


def test_move_requests_reviewers_and_delete():
    f, u, k = world()
    raises(FleetError, f.request_move, u["mia"], [], "testing")
    raises(FleetError, f.request_move, u["mia"], ["A1"], "development")                                           # only into testing or production
    raises(Conflict, f.request_move, u["mia"], ["A1"], "prod")                                                     # development -> production: not in one step
    raises(Conflict, f.request_move, u["mia"], ["A2"], "testing")                                                  # already there
    f.add_member(u["mia"], "development", "A3")                                                                    # a step back, at once
    rid = f.request_move(u["mia"], ["A1", "A3"], "testing", "bench tests done on both")                            # one review for two robots
    r = f.review(u["vic"], rid); assert r["subject"] == "A1, A3" and r["data"]["robots"] == ["A1", "A3"] and r["data"]["froms"] == {"A1": "development", "A3": "development"} and r["needs"] == 3
    raises(Conflict, f.request_move, u["mia"], ["A3"], "testing")                                                 # waiting already
    f.set_authority(u["root"], "max", 3)
    f.complete_review(u["max"], rid, "Move A1 and A3 to testing", "both passed t_R001", "PASS", approved=True)
    g = {x["id"]: x["groups"] for x in f.robots(u["vo"])}; assert g["A1"] == ["testing"] and g["A3"] == ["testing"]
    assert f.review_counts()["PASS"] == 1
    rv = {x["username"]: x for x in f.reviewers(u["vic"])}
    assert rv["root"]["authority"] == 4 and rv["mia"]["authority"] == 3 and rv["ed"]["authority"] == 2 and rv["vo"]["authority"] == 1 and rv["mia"]["authority_label"] == "view, design approve"
    raises(FleetError, f.set_authority, u["root"], "mia", 7); raises(Denied, f.set_authority, u["mia"], "ed", 4)
    rid2 = f.request_move(u["mia"], ["A1"], "prod")
    raises(Denied, f.delete_review, u["ed"], rid2); f.delete_review(u["mia"], rid2)
    raises(NotFound, f.review, u["vic"], rid2)
    assert f.review_counts() == {"PASS": 1, "FAIL": 0, "pending": 0}


if __name__ == "__main__":
    run(globals())
