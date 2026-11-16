"""Seed a demo fleet: one user per role, the groups, and the torso-arm configuration repository (demo/configs) as versions in various states.

    python demo/seed.py            # uses ~/.axonfleet/fleet.db (or --db); refuses a database that already has users
Prints the user names; every password is "demo-pass-1". The robots come from demo/sim_robots.py + Scan + Import in the page.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from axonfleet.service import Fleet  # noqa: E402
from axonfleet import axondrive_io  # noqa: E402

PW = "demo-pass-1"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--db", default=os.path.join(os.path.expanduser("~"), ".axonfleet", "fleet.db")); a = ap.parse_args()
    f = Fleet(a.db)
    if f.has_users():
        print("that database already has users; use --db for a fresh one (or delete it)"); return 1
    root = f.bootstrap_admin("admin", "admin")                            # the demo's first login: admin / admin
    for n, r in (("maria", "manager"), ("marco", "manager"), ("ed", "limited_edit"), ("vera", "view"), ("vlad", "view_only")):
        f.create_user(root, n, PW, r)
    for n, t, a in (("rita", "Test technician", 1), ("ravi", "Test engineer", 2), ("rosa", "Design reviewer", 3), ("ruben", "Release manager", 4)):
        f.create_user(root, n, PW, {1: "view", 2: "limited_edit", 3: "manager", 4: "manager"}[a], authority=a, title=t)        # the reviewer group
    f.set_authority(root, "maria", 3, "Engineering manager"); f.set_authority(root, "marco", 4, "Program manager")
    u = {n: f.login(n, PW) for n in ("maria", "marco", "ed")}; u["admin"] = root
    for g, k, d in (("development", "development", "lab development robots"), ("testing", "testing", "canary test robots"), ("production", "production", "robot park production robots")):
        f.create_group(u["maria"], g, k, d)
    f.create_config(u["ed"], "arm_rcm", "torso_arm", "torso arm with the 12 kg RCM fixture")
    vids = {}
    for p in sorted(glob.glob(os.path.join(HERE, "configs", "*.json"))):
        payload, rtype, stem = axondrive_io.load_file(p)
        vids[stem] = f.create_version(u["ed"], "arm_rcm", payload, notes=json.load(open(p)).get("description", stem))
    f.promote(u["maria"], vids["torso_arm_baseline"], "candidate")
    f.set_policy(root, False)                                          # no testing robot exists yet: released by policy for the demo
    f.promote(u["marco"], vids["torso_arm_baseline"], "released", "baseline released for the demo fleet")
    f.set_policy(root, True)
    f.promote(u["maria"], vids["torso_arm_stiff"], "candidate")
    stiff = f.version(u["ed"], vids["torso_arm_stiff"])["payload"]
    stiff["system"]["motors"][2]["home"]["ff"] = 10.0
    f.request_change(u["ed"], vids["torso_arm_stiff"], stiff, "rotary feed-forward 10 N", "the rotary joint sags with the stiffer linear gains; measured on A2-101")
    print("seeded %s\nsign in as admin / admin; the others use password %s: maria (manager, authority 3) and marco (manager, authority 4), ed (limited edit),\n"
          "vera (view), vlad (view only); reviewers rita (1), ravi (2), rosa (3), ruben (4)" % (a.db, PW))
    print("versions:", ", ".join("%s v%d %s" % (v["config"], v["number"], v["state"]) for v in f.versions(root)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
