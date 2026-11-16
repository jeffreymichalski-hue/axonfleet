"""Find AxonDrive robots and benches on the LAN and import them, so nobody types an id or sees a key.

AxonDrive broadcasts a UDP beacon (fleetlink.py: id, type, configuration, hash, endpoint port). scan() listens for a few seconds and returns
what it heard. import_robots() registers the unknown ones, pulls each one's configuration as a development version, puts the robot in a
group (development by default), hands the robot its key through its endpoint, and remembers the endpoint so a deployment can be pushed to it.
"""
import json
import socket
import time
import urllib.request

BEACON_PORT = 8471


def scan(seconds=4.0, port=BEACON_PORT, bind="0.0.0.0"):
    """{robot id: beacon fields + "addr"} heard within `seconds`."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    except (AttributeError, OSError):
        pass
    s.bind((bind, port))
    s.settimeout(0.5)
    found, end = {}, time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            try:
                data, (host, _p) = s.recvfrom(65535)
            except socket.timeout:
                continue
            try:
                b = json.loads(data.decode("utf-8"))
            except ValueError:
                continue
            if b.get("beacon") != 1 or not b.get("id"):
                continue
            b["addr"] = host
            b["endpoint"] = "http://%s:%d" % (host, int(b.get("port", 8472)))
            found[b["id"]] = b
    finally:
        s.close()
    return found


def _call(url, path, obj=None, timeout=8):
    req = urllib.request.Request(url.rstrip("/") + path, data=json.dumps(obj).encode() if obj is not None else None,
                                 headers={"Content-Type": "application/json"}, method="POST" if obj is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def mark_known(fleet, found):
    """Each heard beacon with "known": whether the fleet already has that robot."""
    out = []
    for rid, b in sorted(found.items()):
        b = dict(b); b["known"] = fleet.store.one("SELECT 1 FROM robots WHERE id=?", (rid,)) is not None
        out.append(b)
    return out


def import_robots(fleet, actor, found, fleet_url, group="development", ids=None):
    """Import the robots in `found` (all unknown ones, or only `ids`). Returns a report per robot."""
    report = []
    for rid, b in sorted(found.items()):
        if ids is not None and rid not in ids:
            continue
        known = fleet.store.one("SELECT endpoint FROM robots WHERE id=?", (rid,))
        if known:
            kp = fleet.store.one("SELECT key_plain FROM robot_keys WHERE robot=?", (rid,))
            if kp is None:
                report.append({"id": rid, "result": "already in the fleet (registered by hand: it keeps its agent key)"}); continue
            try:                                                  # already imported: hand the key over again (fleet.json was deleted) and refresh the address
                if known["endpoint"] != b["endpoint"]:
                    fleet.update_robot(actor, rid, endpoint=b["endpoint"])
                r = _call(b["endpoint"], "/axondrive/key", {"key": kp["key_plain"], "fleet_url": fleet_url, "robot": rid})
                if "type" in b and b["type"] not in ("", "unknown"):
                    cur = fleet.store.one("SELECT type FROM robots WHERE id=?", (rid,))
                    if cur and cur["type"] == "unknown":
                        fleet.store.append(actor.username, "robot.updated", {"id": rid, "type": b["type"]})
                report.append({"id": rid, "result": "already in the fleet: key delivered again" if r.get("ok") else "already in the fleet; the robot refused the key (it holds another: delete its fleet.json)"})
            except Exception as e:
                report.append({"id": rid, "result": "already in the fleet; could not reach it: %s" % e})
            continue
        try:
            key = fleet.register_robot(actor, rid, b.get("type") or "unknown", notes="found by scan at %s" % b.get("addr", "?"), endpoint=b["endpoint"],
                                       simulator=bool(b.get("simulator")))
            if group:
                if not fleet.store.one("SELECT 1 FROM groups WHERE name=?", (group,)):
                    fleet.create_group(actor, group, "development" if group == "development" else "other", "made by import")
                fleet.add_member(actor, group, rid)
            cfg = _call(b["endpoint"], "/axondrive/config")
            name = cfg.get("name") or "%s_config" % rid
            vid = None
            if cfg.get("payload", {}).get("system", {}).get("motors"):
                if not fleet.store.one("SELECT 1 FROM configs WHERE name=?", (name,)):
                    fleet.create_config(actor, name, b.get("type") or "unknown", "imported from %s" % rid)
                vid = fleet.create_version(actor, name, cfg["payload"], notes="imported from %s by scan" % rid)
            r = _call(b["endpoint"], "/axondrive/key", {"key": key, "fleet_url": fleet_url, "robot": rid})
            report.append({"id": rid, "result": "imported", "config": name, "version": vid, "key_delivered": bool(r.get("ok"))})
        except Exception as e:
            report.append({"id": rid, "result": "failed: %s" % e})
    return report


def push_to_robot(fleet, robot_id, endpoint, version_row):
    """Send a version's payload to a robot that runs AxonDrive; returns (ok, message)."""
    key = fleet.store.one("SELECT key_plain FROM robot_keys WHERE robot=?", (robot_id,))
    if key is None:
        return False, "no key kept for %s (registered by hand: it runs the agent instead)" % robot_id
    try:
        r = _call(endpoint, "/axondrive/config", {"key": key["key_plain"], "name": version_row["config"], "payload": json.loads(version_row["payload"]), "version": version_row["id"]})
        return bool(r.get("ok")), "delivered" if r.get("ok") else str(r)
    except Exception as e:
        return False, str(e)
