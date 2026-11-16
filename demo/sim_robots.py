"""Simulated torso-arm robots for the demo: each one announces itself like AxonDrive (beacon + endpoint), reports live activity every few
seconds, and now and then has something go wrong (E-STOP pressed, link lost, a failed test, a local edit = drift) so the alerts show.

    python demo/sim_robots.py --count 4            # A2-101 .. A2-104, all torso arms, beacons on the LAN
    python demo/sim_robots.py --count 4 --quiet    # no faults

Standard library only. The robots keep their keys and assigned configurations in demo/state/<id>/.
"""
import argparse
import json
import math
import os
import random
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from axonfleet.diffing import payload_hash  # noqa: E402


class SimRobot:
    def __init__(self, rid, config_file, port, beacon_port, beacon_target, faults=True):
        self.id, self.port, self.beacon_port, self.beacon_target, self.faults = rid, port, beacon_port, beacon_target, faults
        self.dir = os.path.join(HERE, "state", rid); os.makedirs(self.dir, exist_ok=True)
        self.cfg_path = os.path.join(self.dir, "arm_rcm.json")
        if not os.path.exists(self.cfg_path):
            json.dump(json.load(open(config_file)), open(self.cfg_path, "w"), indent=2)
        self.fleet = json.load(open(os.path.join(self.dir, "fleet.json"))) if os.path.exists(os.path.join(self.dir, "fleet.json")) else {}
        self.cycles, self.enabled, self.estop, self.link_lost, self.last_test, self.last_result, self.test_running = random.randint(1000, 90000), 0, False, False, "", "", False
        self.local_edit = False
        self.session = time.strftime("%Y%m%d_%H%M%S") + "_" + rid
        self.pending_log = ["%s  AxonDrive demo session started" % time.strftime("%H:%M:%S")]
        self.pending_test = None

    def log(self, msg):
        self.pending_log.append("%s  %s" % (time.strftime("%H:%M:%S"), msg))

    def system(self):
        return json.load(open(self.cfg_path))

    def payload(self):
        return {"format": "axondrive.system/1", "system": self.system()}

    def hash(self):
        return payload_hash(self.payload())                        # the same hash AxonFleet keeps: of the wrapped payload

    def info(self):
        return {"id": self.id, "type": "torso_arm", "config": "arm_rcm", "hash": self.hash(), "motors": len(self.system()["motors"]), "port": self.port,
                "simulator": True, "imported": bool(self.fleet.get("key")), "fleet": self.fleet.get("fleet_url", ""), "axondrive": "demo"}

    def beacon(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(json.dumps(dict(self.info(), beacon=1)).encode(), (self.beacon_target, self.beacon_port)); s.close()

    def tick(self):
        self.cycles += 400 * 5
        if self.faults and random.random() < 0.06:
            ev = random.choice(["estop", "link", "test_fail", "test_pass", "drift", "clear", "clear"])
            if ev == "estop": self.estop = True
            elif ev == "link": self.link_lost = True
            elif ev in ("test_fail", "test_pass"): self.run_test("FAIL" if ev == "test_fail" else "PASS")
            elif ev == "drift":
                d = self.system(); d["motors"][0]["limits"]["max_kp"] = 12345.0; json.dump(d, open(self.cfg_path, "w"), indent=2); self.local_edit = True
            else: self.estop = self.link_lost = False
        self.enabled = 0 if (self.estop or self.link_lost) else random.choice([0, 3, 3, 3])

    def run_test(self, outcome):
        """A simulated test run: a report with steps and a 50 Hz recording with a sine, sent to the fleet like AxonDrive does."""
        tid, tname, tdesc = random.choice([("t_R001", "RCM fixture: three sines together, 30 s", "RCM shaker test with the 12 kg fixture: three sines together 30 s, park forward, hold."),
                                           ("tR_R001", "RCM fixture: rotary sine, 30 s", "Arm with the 12 kg RCM fixture: rotary find center, +/-10 deg 8 s sine for 30 s, hold."),
                                           ("tL_R001", "RCM fixture: coupled linear sine, 30 s", "Arm with the 12 kg RCM fixture: coupled Find Home, 30 s coupled sine, hold.")])
        self.last_test, self.last_result = tid, outcome
        self.log("test %s started" % tid); self.log("test %s %s, report written" % (tid, outcome))
        steps = [("system (arm_rcm.json)", "pass", "3 motors running"), ("enable (node 1)", "pass", "enabled, holding"), ("find_center (node 1)", "pass", "stops -34.5 / +34.5 mm"),
                 ("coupled move mL_R002", "pass" if outcome == "PASS" else "fail", "sine ran 30 s, worst tracking error %.2f mm" % (2.9 if outcome == "PASS" else 7.4) + ("" if outcome == "PASS" else " > 5.0 mm allowed")),
                 ("hold (node 1)", "pass", "holding at -27.5 mm")]
        rep = {"test_id": tid, "name": tname, "description": tdesc, "version": "1.0", "type": "parallel", "outcome": outcome, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
               "duration_s": 48.2, "dut": {"name": "RCM 001", "part_number": "RCM-001", "serial": "S/N %s" % self.id},
               "steps": [{"index": i, "label": l, "status": st, "detail": d, "t_start_s": i * 9.0, "t_end_s": i * 9.0 + 8.5} for i, (l, st, d) in enumerate(steps)]}
        rows = ["t_s,actuator__position__fxp_rad,cmd:cmd__actuator__position__rad,actuator__velocity__fxp_radps,actuator__effort__fxp_nm,motor__effort__a__fxp,motor__voltage__fxp_v,driver_fet_temp_A_c"]
        vals = {k: [] for k in rows[0].split(",")[1:]}
        for i in range(0, 2400):
            t = i / 50.0; amp = 0.0275; err = 0.001 if outcome == "PASS" else 0.0074 * math.sin(t * 7)
            cmd = amp * math.sin(2 * math.pi * t / 4); pos = cmd + err; vel = amp * 2 * math.pi / 4 * math.cos(2 * math.pi * t / 4)
            eff = 12.0 * cmd / amp; cur = 2.0 + 1.5 * abs(math.sin(2 * math.pi * t / 4)); volt = 47.5 + 0.2 * math.sin(t); temp = 38.0 + t * 0.02
            for k, v in zip(vals, (pos, cmd, vel, eff, cur, volt, temp)):
                vals[k].append(v)
            rows.append("%.4f," % t + ",".join("%.6g" % vals[k][-1] for k in vals))
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "axondrive"))
            from src import analysis as AN
            an = {"ML_001": AN.analyze([i / 50.0 for i in range(2400)], vals, "linear")}
        except Exception:
            an = {}
        self.pending_test = {"report": rep, "monitor": {"ML_001": "\n".join(rows)}, "analysis": an}

    def report(self):
        if not self.fleet.get("key"):
            return
        drift = []
        if self.fleet.get("assigned_hash") and self.hash() != self.fleet["assigned_hash"]:
            drift = ["system.motors.ML_001.limits.max_kp"]
        body = {"robot": self.id, "key": self.fleet["key"], "version": self.fleet.get("assigned_version"), "hash": self.hash(), "drift": drift, "status": "ok",
                "activity": {"connected": True, "motors": 3, "cycles": self.cycles, "wkc_miss": 0, "enabled": self.enabled, "estop": self.estop, "link_lost": self.link_lost, "faults": "",
                             "config": "arm_rcm.json", "simulator": True, "test_running": self.test_running, "last_test": self.last_test, "last_result": self.last_result},
                "session": self.session, "log": self.pending_log}
        self.pending_log = []
        req = urllib.request.Request(self.fleet["fleet_url"].rstrip("/") + "/api/robot/report", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        if self.pending_test:
            tb = dict(self.pending_test, robot=self.id, key=self.fleet["key"], session=self.session, report_file="%s_%s.csv" % (self.pending_test["report"]["test_id"], time.strftime("%Y%m%d_%H%M%S")), files={}); self.pending_test = None
            req = urllib.request.Request(self.fleet["fleet_url"].rstrip("/") + "/api/robot/test_result", data=json.dumps(tb).encode(), headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=20).read()

    def accept_key(self, key, url, rid):
        if self.fleet.get("key") and self.fleet["key"] != key:
            return False
        self.fleet.update({"key": key, "fleet_url": url}); json.dump(self.fleet, open(os.path.join(self.dir, "fleet.json"), "w")); return True

    def accept_config(self, key, payload, version):
        if key != self.fleet.get("key"):
            return False
        json.dump(payload["system"], open(self.cfg_path, "w"), indent=2)
        self.fleet.update({"assigned_version": version, "assigned_hash": payload_hash(payload)}); json.dump(self.fleet, open(os.path.join(self.dir, "fleet.json"), "w"))
        self.local_edit = False
        return True

    def serve(self):
        r = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, code, obj):
                d = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
            def do_GET(self):
                if self.path == "/axondrive/info": return self._send(200, r.info())
                if self.path == "/axondrive/config": return self._send(200, {"name": "arm_rcm", "payload": r.payload()})
                self._send(404, {})
            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode() or "{}")
                if self.path == "/axondrive/key":
                    ok = r.accept_key(b.get("key"), b.get("fleet_url"), b.get("robot")); return self._send(200 if ok else 409, {"ok": ok, "id": r.id})
                if self.path == "/axondrive/config":
                    ok = r.accept_config(b.get("key"), b.get("payload", {}), b.get("version")); return self._send(200 if ok else 403, {"ok": ok})
                self._send(404, {})
        srv = ThreadingHTTPServer(("0.0.0.0", self.port), H); self.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def run(self):
        self.serve()
        def loop():
            n = 0
            while True:
                try:
                    self.beacon()
                    if n % 2 == 0:
                        self.tick(); self.report()
                except Exception as e:
                    print(self.id, "error:", e)
                n += 1; time.sleep(3)
        threading.Thread(target=loop, daemon=True).start()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--count", type=int, default=4); ap.add_argument("--start", type=int, default=101)
    ap.add_argument("--port", type=int, default=8480); ap.add_argument("--beacon-port", type=int, default=8471); ap.add_argument("--beacon-target", default="255.255.255.255")
    ap.add_argument("--quiet", action="store_true"); ap.add_argument("--config", default=os.path.join(HERE, "configs", "torso_arm_baseline.json"))
    a = ap.parse_args()
    bots = [SimRobot("A2-%d" % (a.start + i), a.config, a.port + i, a.beacon_port, a.beacon_target, not a.quiet) for i in range(a.count)]
    for b in bots:
        b.run(); print("%s announcing, endpoint port %d%s" % (b.id, b.port, ", imported" if b.fleet.get("key") else ""))
    print("Ctrl-C stops them. In AxonFleet: Robots, Scan, Import new robots.")
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
