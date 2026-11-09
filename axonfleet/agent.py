"""The robot's agent: asks the fleet host what it should run, writes the AxonDrive system configuration file, and reports what it runs
and what differs locally (someone edited the file on the robot). Standard library only, so it runs on the robot's own Python."""
import json
import os
import time
import urllib.request

from . import axondrive_io
from .diffing import diff, payload_hash


def _post(url, path, obj):
    req = urllib.request.Request(url.rstrip("/") + path, data=json.dumps(obj).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def check_once(url, robot, key, path):
    """Returns a short description of what happened."""
    local = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            local = axondrive_io.from_system(json.load(fh))
    a = _post(url, "/api/robot/assignment", {"robot": robot, "key": key})["assignment"]
    if a is None:
        _post(url, "/api/robot/report", {"robot": robot, "key": key, "version": None, "hash": payload_hash(local) if local else None, "status": "ok"})
        return "nothing assigned"
    drift = [d["path"] for d in diff(a["payload"], local)] if local else []
    state_path = path + ".axonfleet"
    applied = json.load(open(state_path))["hash"] if os.path.exists(state_path) else None
    if applied != a["payload_hash"]:                           # a new version: write it (a local edit is overwritten, and was reported as drift before)
        axondrive_io.save_file(a["payload"], path)
        json.dump({"version": a["version"], "hash": a["payload_hash"], "label": a["label"], "ts": time.time()}, open(state_path, "w"))
        _post(url, "/api/robot/report", {"robot": robot, "key": key, "version": a["version"], "hash": a["payload_hash"], "drift": [], "status": "ok"})
        return "applied %s" % a["label"]
    _post(url, "/api/robot/report", {"robot": robot, "key": key, "version": a["version"], "hash": payload_hash(local) if local else "", "drift": drift, "status": "ok"})
    return "running %s%s" % (a["label"], (" with local drift: %s" % ", ".join(drift[:5])) if drift else "")


def run_agent(url, robot, key, path, every=0):
    while True:
        try:
            print(time.strftime("%H:%M:%S"), check_once(url, robot, key, path))
        except Exception as e:
            print(time.strftime("%H:%M:%S"), "failed: %s" % e)
        if not every:
            return 0
        time.sleep(every)
