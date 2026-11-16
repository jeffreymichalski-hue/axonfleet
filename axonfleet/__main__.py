"""python -m axonfleet <command>: serve the fleet, keep a peer in step, run a robot agent, or work from the command line."""
import argparse
import getpass
import json
import os
import sys
import threading
import time
import webbrowser

from . import __version__, axondrive_io, sync
from .service import Fleet, FleetError


def _lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]; s.close(); return ip
    except OSError:
        return "127.0.0.1"


def default_db():
    base = os.environ.get("AXONFLEET_HOME") or os.path.join(os.path.expanduser("~"), ".axonfleet")
    return os.path.join(base, "fleet.db")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="axonfleet", description="AxonFleet %s: versioned, reviewed robot configurations for a fleet" % __version__)
    ap.add_argument("--db", default=default_db())
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the web server (the fleet host, or a read-only remote view)")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8470)
    s.add_argument("--read-only", action="store_true", help="every user is view-only on this host (the remote web interface)")
    s.add_argument("--open", action="store_true", help="open the page in the browser")
    s.add_argument("--sync-every", type=int, default=0, help="seconds between syncs with the configured peer (0: none)")
    s.add_argument("--fleet-url", default=None, help="the URL robots reach this host at (default: http://<this machine's LAN address>:port)")
    p = sub.add_parser("peer", help="configure the peer this node syncs with"); p.add_argument("url"); p.add_argument("secret")
    sub.add_parser("sync", help="sync with the configured peer once")
    sub.add_parser("verify", help="check the event chain")
    i = sub.add_parser("import", help="an AxonDrive system configuration (systems/x.json) as a new development version")
    i.add_argument("file"); i.add_argument("--config"); i.add_argument("--user", required=True); i.add_argument("--notes", default="")
    e = sub.add_parser("export", help="a version's payload back to an AxonDrive system configuration file")
    e.add_argument("version"); e.add_argument("out"); e.add_argument("--user", required=True)
    a = sub.add_parser("agent", help="a robot's agent: fetch the assignment from the fleet host, write the local file, report back")
    a.add_argument("url"); a.add_argument("robot"); a.add_argument("key"); a.add_argument("--file", required=True, help="the robot's systems/*.json")
    a.add_argument("--every", type=int, default=0, help="seconds between checks (0: once)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(); return 0
    fleet = Fleet(args.db)
    try:
        if args.cmd == "serve":
            from .server import make_server
            adv = args.fleet_url or "http://%s:%d" % (_lan_ip() if args.host in ("0.0.0.0", "") else args.host, args.port)     # the address robots can reach
            srv = make_server(fleet, args.host, args.port, args.read_only, adv)
            url = "http://%s:%d/" % (args.host, args.port)
            print("AxonFleet %s node %s at %s%s (database %s); robots report to %s" % (__version__, fleet.node_id, url, " read-only" if args.read_only else "", args.db, adv))
            if args.host in ("127.0.0.1", "localhost"):
                print("note: bound to 127.0.0.1, so only robots on this machine can reach it; use --host 0.0.0.0 for robots on the LAN")
            if args.sync_every:
                def loop():
                    while True:
                        time.sleep(args.sync_every)
                        try:
                            u, sec = fleet.store.meta("peer_url"), fleet.store.meta("sync_secret")
                            if u and sec:
                                print("sync:", sync.sync_with(fleet, u, sec))
                        except Exception as ex:
                            print("sync failed: %s" % ex)
                threading.Thread(target=loop, daemon=True).start()
            if args.open:
                threading.Timer(0.5, lambda: webbrowser.open(url)).start()
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                print("\nstopped")
        elif args.cmd == "peer":
            fleet.store.set_meta("peer_url", args.url); fleet.store.set_meta("sync_secret", args.secret); print("peer set")
        elif args.cmd == "sync":
            u, sec = fleet.store.meta("peer_url"), fleet.store.meta("sync_secret")
            if not (u and sec):
                print("no peer configured"); return 1
            print(sync.sync_with(fleet, u, sec))
        elif args.cmd == "verify":
            p = fleet.store.verify_chain(); print("ok: %d events" % fleet.store.one("SELECT COUNT(*) AS n FROM events")["n"] if not p else "\n".join(p)); return 1 if p else 0
        elif args.cmd in ("import", "export"):
            user = fleet.login(args.user, getpass.getpass("password for %s: " % args.user))
            if args.cmd == "import":
                payload, rtype, stem = axondrive_io.load_file(args.file)
                cfg = args.config or stem
                if not fleet.store.one("SELECT 1 FROM configs WHERE name=?", (cfg,)):
                    fleet.create_config(user, cfg, rtype, "imported from %s" % os.path.basename(args.file))
                vid = fleet.create_version(user, cfg, payload, args.notes)
                print("%s v%d created as %s" % (cfg, fleet.version(user, vid)["number"], vid))
            else:
                v = fleet.version(user, args.version); axondrive_io.save_file(v["payload"], args.out); print("wrote %s (%s, %s)" % (args.out, v["label"], v["state"]))
        elif args.cmd == "agent":
            from .agent import run_agent
            return run_agent(args.url, args.robot, args.key, args.file, args.every)
    except FleetError as ex:
        print("error: %s" % ex); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
