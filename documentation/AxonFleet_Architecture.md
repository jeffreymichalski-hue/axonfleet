# AxonFleet Architecture

*Versioned, reviewed robot configurations for a fleet of Apptronik robots. Prototype 0.8.0, November 2026. Jeff Michalski (Mich), jeffreymichalski@apptronik.com.*

## 1. What It Is For

AxonDrive configures one robot at a time: its parameters (Kp, Kd, feed-forward, limits, home, the motor and sensor setup) are saved in a system configuration file. AxonFleet keeps those configurations for a **fleet**: every version is kept, every change is recorded with who, when and why, a configuration moves through **development**, **candidate release** and **released** with the rules each state demands, and a version is pushed to the whole fleet, to a group (a testing group that tries candidates first) or to one robot. A local Python application and a web application track each other, so the fleet is visible from a remote location.

Everything is standard-library Python 3.10+ with SQLite: nothing to install on the Ubuntu 24.04 workstation, on the macOS web host, on a Linux or Windows host, or on a robot. The web page is one file of plain JavaScript and runs in Chrome, Edge and Safari.

## 2. The Rules

### 2.1 Lifecycle of a configuration version

| State | Who changes it | How | Documentation and review | Deployable to |
|---|---|---|---|---|
| development | limited edit and above | edited directly | available (notes), optional | development groups and robots in a development group |
| candidate | through a **change request** only | request (summary + rationale + proposed values) → review → approve or reject | required: a request is documented, and reviewed by someone other than its author | canary and development groups and robots |
| released | nobody | read-only for good; **fork** a new development version to go on | - | fleet, any group, any robot |
| retired | nobody | read-only | - | nothing |

Transitions: development → candidate (a manager; the version must carry notes), candidate → released (a manager who is not the author, with release notes, no open change requests, and after a completed testing deployment), candidate → development (back for more work, with a reason), released → retired (with a reason). The two-person rule and the testing rule can be overridden only by an administrator, only with a written reason, and the override is recorded in the audit trail next to the release.

### 2.2 Roles

| Level | Sees | Does |
|---|---|---|
| view only | dashboard, robots, groups, the *list* of versions | nothing |
| view | plus parameter values, diffs, change requests, deployments, the audit trail | nothing |
| limited edit | the same | create and edit development versions, fork, request changes to candidates, deploy development versions to robots in a development group |
| manager | the same | review and approve, promote, release, retire, deploy candidates to testing groups and released versions anywhere, manage robots and groups |
| admin | the same | users, sync, policy, overrides |

Permissions are a fixed table (`auth.py`); a higher level has everything a lower one has. The remote web host runs **read-only**: every user is a viewer there whatever their role, so a stolen remote session cannot change the fleet.

### 2.3 Fleet, groups and robots

A robot has an id and a type (`torso_arm`, `wheelbase`, ...). A group is `development`, `testing`, `production` or `other`, and **groups alone decide where a version may go**: a development version to development groups or to a robot in a development group, a candidate to canary and development groups, a released version anywhere. A deployment names a version and a target (fleet, group or robot); robots whose type does not match the configuration's robot type are skipped and the skip is noted. The newest deployment that includes a robot is its **assignment**.

### 2.3a Robot groups and reviews

A robot belongs to one group. The group kinds form a ladder, development → testing → production: a step up opens a **review** and waits for it, a step back applies at once, and development → production directly is refused. Reviews are one record for two things: moving one or several robots into a testing or production group, and accepting an AxonDrive configuration change on a candidate; every review form states its subject (the robots and the groups, or the version and the diff) at the top. A review has an id, kind, subject, title, description, requester, creation time, and once complete the reviewer, review date, result (PASS or FAIL), and reason ("review accepted" is filled in for PASS; FAIL needs a written reason). It completes only when the reviewer fills every field and ticks "approved"; otherwise it stays pending, and the page says what is missing. Reviewers carry an **authority** 1–4 (view only; view and change; view and design approve; view and release approve): development → testing and configuration changes need 3, testing → production needs 4, and nobody completes a review they requested, except an administrator, who may review anything including their own requests so the application can be tested quickly. The Review page lists pending and past reviews (each opens as a form in its own window) and lets a manager delete one; reviewers, their titles and authority are managed on the Users page by an admin, which the Review page links to. The dashboard counts reviews passed, rejected and pending.

### 2.4 Registration by discovery

Nobody types a robot id or handles a key. AxonDrive (0.8.22, `fleetlink.py`) broadcasts a UDP beacon on the LAN every 3 s: robot id (the hostname), type (the configuration's robot tag), the configuration it runs and its hash, and the port of a small HTTP endpoint. On the Robots page **Scan** listens for 4 s and lists what it heard, marking what is already in the fleet; **Import new robots** registers the new ones, puts them in a group (lab by default), pulls each one's configuration as a development version, and hands the robot its key through the endpoint. The fleet keeps that key (hashed for authentication, and in clear for pushing) and never shows it. A robot registered by hand still gets its key shown once and runs the stand-alone agent instead.

### 2.5 Live activity, warnings and alerts

Every 5 s an imported AxonDrive reports what it is doing: connected, motors, cycles, working-counter misses, enabled drives, E-STOP, link, drive faults, the configuration loaded and whether it is unsaved, a test running and the last test's verdict. The dashboard shows this live for every robot and refreshes itself. From the reports and the fleet's own state the server derives **alerts** (E-STOP asserted, link lost, drive faults, no report for 90 s, a failed apply) and **warnings** (configuration drift, a deployment not yet applied, a robot that never reported, a deployment that could not be delivered, a test that failed, a change request waiting more than two days, sync conflicts). Anyone with limited edit or above can **acknowledge** one; the acknowledgement is an event like everything else, so it shows who and when, and the alert returns if the condition recurs after a clear.

### 2.6 Test results and session logs

When a test ends on an imported AxonDrive, its report (steps, verdicts, DUT, duration) and the Monitor's recording of every motor over the test (decimated to 50 Hz) are sent to the fleet, which keeps them in a **test repository** indexed per robot, newest first: the **Tests** page lists them, opens one to its steps, and plots the recorded signals in the browser (pick the motor and the signals). The dashboard shows a test running live and its last verdict, which links to the robot's history. Every **Status Log** line of every session is sent too, and the **Logs** page shows them newest first, filtered by robot or session and searched by words. Both arrive as events, so the read-only Mac host has them after a sync.

The recording is the whole test: from AxonDrive 0.8.24 a session recorder writes every motor's 400 Hz history to `reports/<test>_monitor_<motor>.csv` from the moment a test starts to the moment it ends, and `analysis.py` turns it into `<test>_analysis.json` (per-signal min, max, mean, RMS, standard deviation, peak to peak, and the tracking error of position, velocity and effort against their commands). The result sent to the fleet carries the analysis, a 50 Hz copy of each recording, and the paths of the files. **When AxonFleet runs on the same machine as AxonDrive** (the bench on AL-0427: `~/repos/axondrive` beside `~/repos/axonfleet`), the Tests page opens the report text, the full recordings and the analysis file straight from AxonDrive's `reports/` folder, read only, never outside the folder the robot named; on the remote host the same page shows the analysis tables and the 50 Hz copy, which synced as part of the result.

Every test, session log and recording has a short unique id: `T-001` (the first test result the fleet received), `L-001` (the first session heard of), `A-001-ML_001` (one motor's recording and analysis of test 1); numbers come from the order of events, so every node agrees on them. The **Logs**, **Tests** and **Analysis** pages list them newest first with the id, the start and end stamps, and refresh themselves; clicking a line opens the item in its own browser window, laid out like AxonDrive's own screens: the test as the result screen (colored verdict banner, DUT line, the Progress table), the session as the Status Log (monospace, filterable, copyable), the recording as the Monitor (stacked signal bands with a signal picker by category and group, then the statistics).

**Signal names and groups are one catalog for both programs.** AxonDrive's `src/signals.py` names every telemetry and command field in plain words with its unit for the drive kind (rotary or linear) and files it under Physical (position, velocity, acceleration), Mechanical (effort, spring, load), Electrical (currents, voltages, power), Temperature (drive, motor, encoder), Command (position, velocity, effort, gains, mode), Encoders / Feedback (absolute encoder, quadrature, stepper, position sensor) and Status (faults, status words, link and timing). `tools/export_signal_rules.py` writes the same rules to AxonFleet's `web/signal_rules.json`, which the page's `signals.js` applies, so the Monitor in AxonDrive and the Monitor view in AxonFleet show the same names in the same groups. Both have a "raw field names" switch for developers. The fleet's plot zooms at the cursor with the wheel (or + / -), pans by dragging or shift+wheel, and Fit shows the whole recording.

### 2.7 Readable configurations

A configuration is shown as tables, not JSON: per motor, Identity, Limits, Home, Manual, Control, Mechanics and a Moves table (one column per move), then Couplings, with the same names and units AxonDrive's Parameters page uses. A diff is a table of motor, group, parameter, was, now, units. The raw JSON stays behind a "developers" link.

## 3. How It Is Built

### 3.1 One log of events, two kinds of tables

Everything that happens is an **event**: `user.created`, `version.created`, `version.edited`, `version.state_changed`, `change.requested`, `change.reviewed`, `deployment.created`, `robot.reported`, ... Events are appended and never changed. The tables the applications read (users, robots, versions, changes, deployments, reports) are a **projection**: replaying the log in order rebuilds them, and `rebuild()` does exactly that. This gives three things for free:

* **A complete audit trail.** The log *is* the history; nothing can be changed without leaving a trace (passwords, robot keys and payloads are stripped when the trail is shown).
* **Tamper evidence.** Each node's events are hash-chained (every event carries the hash of its predecessor), and `verify` re-reads the chain. An edit made straight in the database file is found.
* **Two nodes that converge.** Each node has an id and a sequence; an event is identified by `(origin, seq)` and ordered by a Lamport clock. Two nodes exchange the events the other lacks, replay, and hold the same tables.

### 3.2 Conflicts

When two nodes work apart, a late event can arrive after another has changed the rules: a change approved on the web host after the same version was released on the fleet host. The projector applies the rule again at replay: the release stands, the late approval is **not applied** and is listed as a **conflict** (what, who, why), on both nodes. Nothing is lost: the request stays open for the version it was written against and can be re-made against a fork. Concurrent *additions* (two versions created on two nodes) simply both exist, numbered by the total order so both nodes agree on `v1` and `v2`.

### 3.3 Sync

`python -m axonfleet peer URL SECRET` on each side; then `sync` once, `serve --sync-every 60` to keep going, or **Sync now** on the admin page. Requests between nodes are signed (HMAC-SHA256 over method, path, time and body) and refused when more than five minutes old, so they cannot be replayed. Ingest verifies every event's hash and its place in its origin's chain; a gap or a rewritten event rejects that origin's batch.

**The secret is the trust.** A peer that holds it can push any event, including a new administrator (the tests show it). Therefore: one secret per peer pair, generated (`python -c "import secrets;print(secrets.token_urlsafe(32))"`), kept out of version control, rotated when a host is retired, and the web host behind TLS (see 4.2). A future step is to sign events with per-node keys instead of trusting the channel.

### 3.4 Robots

Two kinds. A robot found by **Scan** runs AxonDrive: the fleet pushes a deployment straight to its endpoint (`POST /axondrive/config`, written to `systems/<name>.json`; the operator loads it from the Robots page, nothing moves by itself) and the robot reports every 5 s. A robot registered by hand runs the agent (`python -m axonfleet agent URL ROBOT KEY --file systems/arm.json --every 300`), which asks the fleet what it should run, writes the file, and reports the version, the hash of its file and the **drift** (the parameter paths that differ from the assigned version, when someone edited the file on the robot). Either way the dashboard shows every robot as `in sync`, `update pending`, `drift`, `no report` or `unassigned`.

The endpoint accepts the first key it is given and refuses any other (trust on first import: `fleet.json` beside `axondrive_settings.json` records it; delete the file to re-import); a configuration push must carry that key. The beacon is a broadcast and carries nothing secret.

### 3.5 Payloads and diffs

A configuration payload is any JSON object; AxonDrive's `systems/*.json` is wrapped as `{"format": "axondrive.system/1", "system": {...}}` (`axondrive_io.py`), so nothing in the file is lost. A diff flattens both payloads to dotted paths, keying lists of motors by their `id`, so `system.motors.ML_001.limits.max_kp 55000 -> 60000` reads the same whatever the motor's position in the list. The same diff is shown for a change request, between a version and its parent, and by the agent for drift. Payloads are hashed (SHA-256 of the canonical JSON) and the hash is what robots report.

## 4. Deployment

### 4.1 Hosts

| Host | Runs | Role |
|---|---|---|
| AL-0427 (Ubuntu 24.04) | `python -m axonfleet serve --open` | the **fleet host**: where changes are made; the database in `~/.axonfleet/fleet.db` |
| Mac (macOS) | `python3 -m axonfleet serve --host 0.0.0.0 --read-only --sync-every 60` | the **remote view**: the same accounts, the same data, nothing can be changed there |
| any Linux or Windows host | the same command | another view, or the fleet host if the roles are swapped |
| each robot | `python -m axonfleet agent ...` | fetches its assignment and reports |

The "local Python app" of the brief is the fleet host's server opened in the local browser (`--open`); it needs no network and the page is the same one the remote sees. A Tk front end was not built: a browser page is the one interface that is identical on both hosts and in all three browsers.

### 4.2 Security

Passwords are PBKDF2-HMAC-SHA256 (200 000 rounds, per-user salt); five failed logins lock a name for a minute; sessions are HttpOnly, SameSite=Strict cookies that expire after eight idle hours; every state-changing request carries a CSRF token; the page sets a content-security policy and is never framed. The server speaks plain HTTP: put the remote host behind a TLS reverse proxy (Caddy or nginx) or an SSH tunnel; on the fleet host bind to 127.0.0.1 (the default). Robot keys are hashed like passwords. The last administrator cannot be demoted or disabled.

### 4.3 Files

```
axonfleet/
  diffing.py       canonical JSON, payload hash, flatten, diff
  auth.py          roles, permissions, password hashing
  db.py            the event store, the hash chain, the projector, rebuild, ingest
  service.py       every operation and every rule (the only place rules live)
  sync.py          signed peer exchange
  server.py        the JSON API, sessions, CSRF, read-only mode, robot and peer endpoints
  agent.py         the robot's agent (robots that do not run AxonDrive)
  discovery.py     scan for beacons, import found robots, push a version to a robot's endpoint
  axondrive_io.py  AxonDrive system configuration <-> payload
  __main__.py      serve | peer | sync | verify | import | export | agent
  web/             index.html, app.css, app.js (no framework, no build)
tests/             test_core.py, test_sync.py, test_server.py, test_discovery.py (24 tests, loopback server and a simulated robot included)
demo/              configs/ four torso-arm configurations; seed.py (users of every role, groups, the configurations as versions);
                   sim_robots.py (simulated robots that announce themselves, report, and now and then press E-STOP or drift)
```

## 5. Data Model

```
events(id, origin, seq, lamport, ts, actor, type, payload, prev_hash, hash)      the log
users(username, salt, pw_hash, role, active)
robots(id, name, type, tags, key_salt, key_hash, retired)   groups(name, kind)   group_members(grp, robot)
configs(name, robot_type)
versions(id, config, number, state, payload, payload_hash, parent, author, notes, decided_by, decided_at)
changes(id, version, summary, rationale, payload, payload_hash, status, author, reviewer, comment)
deployments(id, version, target_kind, target_name, created_by)   deployment_robots(deployment, robot, status, hash)
reports(robot, version, hash, drift, status, ts, activity)   alerts_ack(key, who, ts)   test_results(id, robot, session, test_id, outcome, started, duration_s, report, monitor, analysis, files)   logs(n, robot, session, ts, line)   robot_keys(robot, key_plain)   conflicts(event_id, reason)
```

SQLite was chosen over a server database because the brief asks for a local application that works alone, and over a NoSQL store because the data is small, relational and must replay deterministically. The event log is the only thing that needs to be durable; the tables are rebuilt from it. Moving the log to PostgreSQL later changes `db.py` only.

## 6. The Link to AxonDrive

AxonDrive 0.8.21 records every parameter change in `changelog/param_changes.jsonl` and shows what a configuration load would change before it is loaded. AxonDrive 0.8.22 adds `fleetlink.py`: the beacon, the endpoint and the reporter of sections 2.4 and 2.5, started with the application and switched off with `AXONDRIVE_NO_FLEET=1`. The simulator announces itself as `sim-<hostname>`, so a bench is imported exactly like a robot. `python -m axonfleet import systems/x.json --user ...` and `export` remain for files. Planned: AxonDrive's Robots page shows the assigned version and offers "send this configuration to the fleet".

## 7. The Demo

```
python demo/seed.py                                   # users of every role, groups, four torso-arm configurations (one released, one candidate with an open change)
python -m axonfleet serve --open                      # the fleet host (sign in as admin / demo-pass-1)
python demo/sim_robots.py --count 4                   # four simulated torso arms announcing on the LAN
python run_axondrive.py --sim                         # (in ~/repos/axondrive) the real bench, announcing as sim-<hostname>
```
1. **Registration**: Robots, Scan, Import new robots into `development`; the robots appear with their configurations as development versions.
2. **Live monitoring**: Dashboard, live table updating every 5 s: cycles, enabled drives, E-STOP, link, tests.
3. **Remote configuration management**: open `arm_rcm v4` (candidate), review the open change request (sign in as marco), approve it, deploy to the testing group; the simulated robots receive it and turn `in sync`. Sign in on the Mac's read-only host to show the same pages with nothing editable.
4. **Security and roles**: sign in as vlad (view only: no parameter values), vera (view), ed (edits a development version, cannot release), maria (cannot release her own version; marco can); the Audit page shows every action with who and when; the sync page shows the event chain verifying.
5. **Warnings and alerts**: the simulated robots press E-STOP, lose the link, fail a test and edit their own files at random: the dashboard's alert cards and the list react within 5 s; acknowledge one and it moves down with the acknowledger's name.
6. **Tests, analysis and logs**: run `t_R001` on the bench; Tests lists it within seconds with its verdict, opens to the steps, the analysis per motor (tracking error, statistics by group), the files on this machine and the three motors' recorded signals with plain names; the simulated robots add passed and failed runs of their own. Logs shows the bench's Status Log, searchable (try "enable" or "analysis").
7. **Sign-in**: the seed's first login is admin / admin; the Users page warns until it is changed.

## 8. Prototype Status and Next Steps

Built and tested: sections 2 to 7. Not built: TLS (use a proxy), per-node event signing, a Tk front end, e-mail or Slack notification of open reviews, scheduled deployments with rollback, and firmware versions alongside parameters. The first real use should be one configuration, one lab robot and one canary robot, with the fleet host on AL-0427 and the Mac as the remote view.
