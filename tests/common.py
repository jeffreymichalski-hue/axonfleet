import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from axonfleet.service import Fleet, FleetError, Denied, Conflict, NotFound, Locked
from axonfleet import auth

PW = "correct horse"


def world(path=":memory:", node_id=None):
    """A fleet with one user of each level, a lab and a testing group and a production group, and robots of two types."""
    f = Fleet(path, node_id)
    root = f.bootstrap_admin("root", PW)
    for name, role in (("mia", "manager"), ("max", "manager"), ("ed", "limited_edit"), ("vic", "view"), ("vo", "view_only")):
        f.create_user(root, name, PW, role)
    u = {n: f.login(n, PW) for n in ("root", "mia", "max", "ed", "vic", "vo")}
    keys = {}
    for rid, rtype in (("A1", "arm"), ("A2", "arm"), ("A3", "arm"), ("A4", "arm"), ("W1", "wheelbase")):
        keys[rid] = f.register_robot(u["mia"], rid, rtype)
    f.create_group(u["mia"], "development", "development"); f.create_group(u["mia"], "testing", "testing"); f.create_group(u["mia"], "prod", "production")
    for g, rs in (("development", ["A1"]), ("testing", ["A2"]), ("prod", ["A3", "A4", "W1"])):
        for r in rs:
            f.add_member(u["mia"], g, r)
    return f, u, keys


PAYLOAD = {"format": "axondrive.system/1", "system": {"motors": [{"id": "ML_001", "limits": {"max_kp": 55000.0}, "home": {"fast": 25.0}}]}}


def changed(kp=60000.0, fast=25.0):
    p = {"format": PAYLOAD["format"], "system": {"motors": [{"id": "ML_001", "limits": {"max_kp": kp}, "home": {"fast": fast}}]}}
    return p


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return str(e)
    raise AssertionError("expected %s" % exc.__name__)


def run(globs):
    for name, fn in sorted(globs.items()):
        if name.startswith("test_") and callable(fn):
            fn(); print("ok", name)
