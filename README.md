# AxonFleet 0.4

Versioned, reviewed robot configurations for a fleet, with discovery, live monitoring and alerts. Standard-library Python 3.10+ and SQLite; one plain-JavaScript page (Chrome, Edge, Safari). See `documentation/AxonFleet_Architecture.pdf`, section 7 for the demo.

```bash
for t in tests/test_*.py; do python $t; done
python demo/seed.py                       # admin / admin, the other demo users (demo-pass-1), groups, torso-arm configurations
python -m axonfleet serve --open          # the fleet host
python demo/sim_robots.py --count 4       # simulated torso arms on the LAN; then Robots > Scan > Import new robots
python3 -m axonfleet serve --host 0.0.0.0 --read-only --sync-every 60   # the remote view (the Mac), after: python -m axonfleet peer URL SECRET
```
