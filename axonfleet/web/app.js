/* AxonFleet web page: one file of plain JavaScript (no framework, no build step), works in Chrome, Edge and Safari.
   Everything comes from the JSON API; the page only shows what the user's role may see. */
"use strict";
var ME = null, INFO = null, CSRF = null, PAGE = "dashboard";
var $ = function (s) { return document.querySelector(s); };
var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); };
function toast(msg, bad) { var t = $("#toast"); t.textContent = msg; t.style.display = "block"; t.style.borderColor = bad ? "var(--bad)" : "var(--edge)"; clearTimeout(t._h); t._h = setTimeout(function () { t.style.display = "none"; }, 5000); }
function api(method, path, body) {
  var h = {"Content-Type": "application/json"}; if (CSRF) h["X-AxF-CSRF"] = CSRF;
  return fetch(path, {method: method, headers: h, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin"}).then(function (r) {
    return r.json().then(function (j) { if (!r.ok) { throw new Error(j.error || r.statusText); } return j; });
  });
}
var get = function (p) { return api("GET", p); }, post = function (p, b) { return api("POST", p, b || {}); };
function can(p) { return ME && ME.permissions.indexOf(p) >= 0; }
function pill(s) { return '<span class="pill ' + esc(s) + '">' + esc(String(s).replace("_", " ")) + "</span>"; }
function fmt(v) { return v === null || v === undefined ? "" : (typeof v === "object" ? JSON.stringify(v) : String(v)); }
function show(html) { $("#main").innerHTML = html; }
function fail(e) { toast(e.message, true); }

/* ---------------------------------------------------------------- login */
function start() {
  get("/api/info").then(function (info) {
    INFO = info;
    if (info.needs_bootstrap) { return bootstrapPage(); }
    return get("/api/me").then(function (me) { ME = me; CSRF = me.csrf; if (location.hash.indexOf("#view/") === 0) { return standalone(); } nav(); go(location.hash.slice(1).split("?")[0] || PAGE); }, loginPage);
  }).catch(fail);
}
function bootstrapPage() {
  show('<div class="login"><h1>AxonFleet</h1><p>No users yet: create the first administrator.</p><input id="u" placeholder="user name"><input id="p" type="password" placeholder="password (8+ characters)"><button id="go">Create</button></div>');
  $("#go").onclick = function () { post("/api/bootstrap", {username: $("#u").value, password: $("#p").value}).then(function () { toast("administrator created: sign in"); start(); }).catch(fail); };
}
function loginPage() {
  show('<div class="login"><h1>AxonFleet</h1><p class="muted">node ' + esc(INFO.node) + (INFO.read_only ? ' - <b>read-only view</b>' : "") + '</p><input id="u" placeholder="user name"><input id="p" type="password" placeholder="password"><button id="go">Sign in</button></div>');
  var doit = function () { post("/api/login", {username: $("#u").value, password: $("#p").value}).then(function (r) { CSRF = r.csrf; return get("/api/me"); }).then(function (me) { ME = me; nav(); go("dashboard"); }).catch(fail); };
  $("#go").onclick = doit; $("#p").onkeydown = function (e) { if (e.key === "Enter") { doit(); } };
}
function nav() {
  var items = [["dashboard", "Dashboard"], ["robots", "Robots"], ["groups", "Groups"], ["versions", "Configurations"], ["review", "Review"], ["deployments", "Deployments"]];
  if (can("audit.view")) { items.push(["logs", "Logs"]); }
  if (can("deployments.view")) { items.push(["tests", "Tests"], ["analysis", "Analysis"]); }
  if (can("audit.view")) { items.push(["audit", "Audit"]); }
  if (can("users.manage")) { items.push(["users", "Users"], ["sync", "Sync"]); }
  items.push(["settings", "Settings"]);
  $("#nav").innerHTML = items.map(function (i) { return '<a href="#' + i[0] + '" data-p="' + i[0] + '">' + i[1] + "</a>"; }).join("");
  $("#who").innerHTML = esc(ME.username) + " (" + esc(INFO.labels[ME.role]) + ")" + (ME.read_only ? " - read-only host" : "") + ' <button class="sec" id="out">Sign out</button>';
  $("#out").onclick = function () { post("/api/logout").then(function () { ME = null; CSRF = null; loginPage(); }); };
}
function go(p) { PAGE = p; if (p !== "dashboard") { stopLive(); } document.querySelectorAll("#nav a").forEach(function (a) { a.className = a.dataset.p === p ? "on" : ""; }); (PAGES[p] || PAGES.dashboard)().catch(fail); }
window.addEventListener("hashchange", function () { if (ME) { if (location.hash.indexOf("#view/") === 0) { standalone(); } else { go(location.hash.slice(1).split("?")[0] || "dashboard"); } } });
function openWindow(kind, a, b) { window.open(location.pathname + "#view/" + kind + "/" + encodeURIComponent(a) + (b ? "/" + encodeURIComponent(b) : ""), "axf_" + kind + "_" + a, "width=1250,height=820"); }
function standalone() {
  var p = location.hash.slice(6).split("/").map(decodeURIComponent);
  document.querySelector("header").style.display = "none";
  stopLive();
  if (p[0] === "test") { return viewTest(p[1]); }
  if (p[0] === "log") { return viewLog(p[1], p[2]); }
  if (p[0] === "analysis") { return viewAnalysis(p[1], p[2]); }
  if (p[0] === "review") { return viewReview(p[1]); }
  show("<p class='muted'>nothing to show</p>");
}
function lnk(kind, a, b, text) { return '<a href="#" class="xl" data-k="' + kind + '" data-a="' + esc(a) + '"' + (b ? ' data-b="' + esc(b) + '"' : "") + '>' + esc(text) + "</a>"; }
function xlinks() { document.querySelectorAll("a.xl").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); e.stopPropagation(); openWindow(a.dataset.k, a.dataset.a, a.dataset.b); }; }); }
function related(parts) { return '<div class="related"><span class="muted">Related:</span> ' + (parts.length ? parts.join(" &nbsp;|&nbsp; ") : '<span class="muted">none</span>') + "</div>"; }
function stampSpan(s) { return s ? esc(String(s).slice(0, 19).replace("T", " ")) : '<span class="muted">-</span>'; }
function listTimer(fn) { stopLive(); LIVE_TIMER = setInterval(function () { fn().catch(function () {}); }, 5000); }

/* ---------------------------------------------------------------- pages */
var PAGES = {};
var LIVE_TIMER = null;
function stopLive() { if (LIVE_TIMER) { clearInterval(LIVE_TIMER); LIVE_TIMER = null; } }
function alertsHtml(al) {
  if (!al.length) { return '<p class="ok">No warnings or alerts.</p>'; }
  return '<table><tr><th>Level</th><th>Robot</th><th>What</th><th></th></tr>' + al.map(function (a) {
    return '<tr' + (a.acked ? ' class="muted"' : '') + '><td>' + pill(a.level) + '</td><td>' + esc(a.robot) + '</td><td>' + esc(a.text) + (a.acked ? ' <span class="muted">(acknowledged by ' + esc(a.acked_by) + ')</span>' : '') + '</td><td>' +
      (!a.acked && can("changes.request") ? '<button class="sec ack" data-k="' + esc(a.key) + '">Acknowledge</button>' : '') + '</td></tr>';
  }).join('') + '</table>';
}
function liveHtml(rows) {
  if (!rows.length) { return '<p class="muted">no robots yet - Robots, Scan</p>'; }
  return '<table><tr><th>Robot</th><th>State</th><th>Last report</th><th>Config</th><th>Motors</th><th>Cycles</th><th>Enabled</th><th>E-STOP</th><th>Link</th><th>Test</th></tr>' + rows.map(function (r) {
    var a = r.activity || {};
    return '<tr><td><b>' + esc(r.id) + '</b></td><td>' + pill(r.sync) + '</td><td>' + (r.age_s == null ? '<span class="muted">never</span>' : (r.age_s > 90 ? '<span class="bad">' : '<span class="ok">') + r.age_s + ' s ago</span>') +
      '</td><td>' + esc(a.config || r.assigned || '') + (a.unsaved ? ' <span class="warn">unsaved</span>' : '') + '</td><td>' + esc(a.motors == null ? '' : a.motors) + '</td><td>' + esc(a.cycles == null ? '' : a.cycles) +
      '</td><td>' + esc(a.enabled == null ? '' : a.enabled) + '</td><td>' + (a.estop ? '<span class="bad">ASSERTED</span>' : (a.connected ? '<span class="ok">clear</span>' : '')) + '</td><td>' + (a.link_lost ? '<span class="bad">lost</span>' : (a.connected ? '<span class="ok">ok</span>' : '')) +
      '</td><td>' + (a.test_running ? '<span class="warn">running</span>' : (a.last_test ? esc(a.last_test) + ' ' + pill((a.last_result || '').toLowerCase() === 'pass' ? 'in_sync' : (a.last_result ? 'failed' : 'none')) : '')) + '</td></tr>';
  }).join('') + '</table>';
}
PAGES.dashboard = function () {
  stopLive();
  var draw = function () {
    return Promise.all([get("/api/dashboard"), get("/api/prefs")]).then(function (res) {
      var d = res[0], detail = res[1].dashboard === "detail";
      var fleetBox = function (f) {
        var types = Object.keys(f.by_type).sort();
        var run = f.running.length ? f.running.map(function (r) { return "<div><span>" + esc(r.label) + " " + pill(r.state) + "</span><span>" + r.robots + "</span></div>"; }).join("") : (f.total ? '<div class="muted">no configuration deployed</div>' : "");
        return '<div class="card fleet' + (detail ? " big" : "") + '"><span class="muted">' + esc(f.name) + (f.kind ? " " + pill(f.kind) : "") + '</span><b>' + f.total + "</b>" +
          (f.description ? '<div class="muted" style="font-size:12px">' + esc(f.description) + "</div>" : "") +
          (detail ? '<div class="types">' + (types.length ? types.map(function (t) { return "<div><span>" + esc(t) + "</span><span>" + f.by_type[t] + "</span></div>"; }).join("") : '<div class="muted">no robots</div>') + "</div>" : "") +
          '<div class="types"><div class="muted">running</div>' + run + (f.unassigned && f.total ? "<div><span class='muted'>no configuration</span><span>" + f.unassigned + "</span></div>" : "") + "</div></div>";
      };
      var fleetsHtml = '<div class="cards">' + d.fleets.map(fleetBox).join("") + "</div>";
      var rv = d.reviews || {};
      var s = d.sync, cards = [["Robots", d.robots], ["Alerts", d.alert_counts.alert, d.alert_counts.alert ? "bad" : "ok"], ["Warnings", d.alert_counts.warning, d.alert_counts.warning ? "warn" : ""],
        ["Reviews passed", rv.PASS || 0, "ok"], ["Reviews rejected", rv.FAIL || 0, rv.FAIL ? "bad" : ""], ["Reviews pending", rv.pending || 0, rv.pending ? "warn" : ""], ["Open changes", d.open_changes, d.open_changes ? "warn" : ""]];
      var sync = [["Configuration sync", s.in_sync || 0, "ok"], ["Out of sync", s.drift || 0, s.drift ? "bad" : ""], ["Update pending", s.update_pending || 0, s.update_pending ? "warn" : ""], ["No report", s.no_report || 0, s.no_report ? "warn" : ""], ["Unassigned", s.unassigned || 0]];
      show("<h1>Fleet <span class='muted' style='font-size:13px'>live, refreshes every 5 s</span></h1>" + (ME.read_only ? '<div class="banner">Read-only view: changes are made on the fleet host and arrive here by sync.</div>' : "") +
        "<h2>Fleets <span class='muted' style='font-size:13px'>robot groups: how many robots, and which configuration version they run (development, candidate or released)</span></h2>" + fleetsHtml + "<h2>Status</h2>" +
        '<div class="cards">' + cards.map(function (c) { return '<div class="card"><span class="muted">' + c[0] + '</span><b class="' + (c[2] || "") + '">' + c[1] + "</b></div>"; }).join("") + "</div>" +
        "<h2>Configuration sync <span class='muted' style='font-size:13px'>robots running the configuration assigned to them</span></h2>" +
        '<div class="cards">' + sync.map(function (c) { return '<div class="card"><span class="muted">' + c[0] + '</span><b class="' + (c[2] || "") + '">' + c[1] + "</b></div>"; }).join("") + "</div>" +
        "<h2>Warnings and alerts</h2>" + alertsHtml(d.alerts) + "<h2>Live activity</h2>" + liveHtml(d.live) +
        '<p class="muted">Node ' + esc(d.node) + " - " + d.events + " events - testing-group run required before release: " + (d.policy.require_canary ? "yes" : "no") + "</p>");
      document.querySelectorAll("button.ack").forEach(function (b) { b.onclick = function () { post("/api/alerts/ack", {key: b.dataset.k}).then(draw).catch(fail); }; });
    });
  };
  LIVE_TIMER = setInterval(function () { if (PAGE === "dashboard") { draw().catch(function () {}); } else { stopLive(); } }, 5000);
  return draw();
};
PAGES.robots = function () {
  stopLive();
  return get("/api/robots").then(function (rs) {
    var h = "<h1>Robots</h1>";
    if (can("robots.manage")) {
      h += '<p><button id="scan">Scan the LAN for AxonDrive robots</button> <span class="muted">listens 4 s for AxonDrive beacons</span></p><div id="found"></div>' +
           '<details><summary class="muted">Register by hand (a robot that does not run AxonDrive; it runs the agent with the key shown once)</summary><form class="row" id="f"><input name="id" placeholder="id" required><input name="type" placeholder="type (torso_arm)" required><button>Register</button></form></details>';
    }
    h += "<table><tr><th>Robot</th><th>Type</th><th>Groups</th><th>Assigned</th><th>Reports</th><th>State</th><th>Link</th></tr>" + rs.map(function (r) {
      return "<tr><td><b>" + esc(r.id) + "</b>" + (r.simulator ? ' <span class="pill">simulator</span>' : "") + (r.retired ? ' <span class="muted">retired</span>' : "") + "</td><td>" + esc(r.type) + "</td><td>" + esc(r.groups.join(", ")) +
        "</td><td>" + (r.assigned ? esc(r.assigned.label) + " " + pill(r.assigned.state) : '<span class="muted">-</span>') + "</td><td>" + (r.reported ? esc(r.reported.label) + ' <span class="muted">' + esc(r.reported.ts.slice(0, 16)) + "</span>" : '<span class="muted">never</span>') +
        "</td><td>" + pill(r.sync) + (r.drift.length ? '<br><span class="bad">' + esc(r.drift.join(", ")) + "</span>" : "") + "</td><td>" + (r.endpoint ? '<span class="ok">AxonDrive</span>' : '<span class="muted">agent</span>') + "</td></tr>";
    }).join("") + "</table><p class='muted'>Where a version may go is decided by groups: development versions to development groups, candidates to testing and development groups, released versions anywhere.</p>";
    show(h);
    if ($("#f")) { $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/robots", {id: f.id.value, type: f.type.value}).then(function (r) { show("<h1>Robot registered</h1><p>Its key, shown once. Put it in the robot's agent command:</p><pre>" + esc(r.key) + "</pre><button id='b'>Back</button>"); $("#b").onclick = function () { go("robots"); }; }).catch(fail); }; }
    if ($("#scan")) { $("#scan").onclick = function () {
      $("#found").innerHTML = '<p class="muted">listening ...</p>';
      post("/api/scan", {seconds: 4}).then(function (r) {
        var f = r.found;
        if (!f.length) { $("#found").innerHTML = '<p class="warn">Nothing heard. Is AxonDrive running on the same network (it announces every 3 s)?</p>'; return; }
        $("#found").innerHTML = '<table><tr><th></th><th>Robot</th><th>Type</th><th>Configuration</th><th>Motors</th><th>Address</th><th></th></tr>' + f.map(function (b) {
          return '<tr><td><input type="checkbox" class="imp" data-id="' + esc(b.id) + '"' + (b.known ? '' : ' checked') + '></td><td><b>' + esc(b.id) + '</b>' + (b.simulator ? ' <span class="pill">simulator</span>' : '') + '</td><td>' + esc(b.type) + '</td><td>' + esc(b.config) + '</td><td>' + esc(b.motors) + '</td><td>' + esc(b.addr) + '</td><td>' + (b.known ? '<span class="ok">in the fleet</span> <span class="muted">(tick to re-link: the key is delivered again)</span>' : '<span class="warn">new</span>') + '</td></tr>';
        }).join('') + '</table><p>Put new robots in group <select id="grp"><option>development</option><option>testing</option><option>production</option></select> <button id="imp">Import ticked robots</button></p>';
        $("#imp").onclick = function () {
          var ids = Array.prototype.map.call(document.querySelectorAll("input.imp:checked"), function (c) { return c.dataset.id; });
          if (!ids.length) { return toast("nothing selected"); }
          post("/api/import_robots", {ids: ids, group: $("#grp").value, host: location.host}).then(function (r) {
            toast(r.report.map(function (x) { return x.id + ": " + x.result + (x.version ? " (" + x.config + ")" : ""); }).join("; ")); go("robots");
          }).catch(fail);
        };
      }).catch(fail);
    }; }
  });
};
PAGES.groups = function () {
  return Promise.all([get("/api/groups"), get("/api/robots")]).then(function (a) {
    var gs = a[0], rs = a[1], m = can("groups.manage"), h = "<h1>Groups</h1>";
    if (m) { h += '<form class="row" id="f"><input name="name" placeholder="name" required><select name="kind"><option>development</option><option>testing</option><option>production</option><option>other</option></select><input name="description" placeholder="description"><button>Create</button></form>'; }
    h += "<table><tr><th>Group</th><th>Kind</th><th>Description</th><th>Members</th>" + (m ? "<th></th>" : "") + "</tr>" + gs.map(function (g) {
      return "<tr><td><b>" + esc(g.name) + "</b>" + (m ? ' <a href="#" class="rn" data-g="' + esc(g.name) + '" title="rename">rename</a>' : "") + "</td><td>" + (m ? '<select class="gk" data-g="' + esc(g.name) + '">' + ["development", "testing", "production", "other"].map(function (k) { return "<option" + (k === g.kind ? " selected" : "") + ">" + k + "</option>"; }).join("") + "</select>" : pill(g.kind)) + "</td><td>" + esc(g.description) + (m ? ' <a href="#" class="gd" data-g="' + esc(g.name) + '" data-d="' + esc(g.description) + '">edit</a>' : "") + "</td><td>" + g.members.map(function (r) { return esc(r) + (m ? ' <a href="#" data-g="' + esc(g.name) + '" data-r="' + esc(r) + '" class="rm">x</a>' : ""); }).join(", ") +
        "</td>" + (m ? '<td><select data-g="' + esc(g.name) + '" class="add"><option value="">add robot ...</option>' + rs.filter(function (r) { return g.members.indexOf(r.id) < 0; }).map(function (r) { return "<option>" + esc(r.id) + "</option>"; }).join("") + "</select></td>" : "") + "</tr>";
    }).join("") + "</table><p class='muted'>A robot is in one group. Moving it up the ladder (development, testing, production) opens a review and waits; moving it back applies at once; development to production goes through testing.</p>";
    show(h);
    if ($("#f")) { $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/groups", {name: f.name.value, kind: f.kind.value, description: f.description.value}).then(function () { go("groups"); }).catch(fail); }; }
    document.querySelectorAll("select.add").forEach(function (s) { s.onchange = function () { if (s.value) { post("/api/groups/" + s.dataset.g + "/add", {robot: s.value}).then(function (r) { if (r.review) { toast("a move up the ladder needs a review: " + r.review + " opened on the Review page"); } go("groups"); }).catch(fail); } }; });
    document.querySelectorAll("a.rm").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); post("/api/groups/" + a.dataset.g + "/remove", {robot: a.dataset.r}).then(function () { go("groups"); }).catch(fail); }; });
    document.querySelectorAll("select.gk").forEach(function (s) { s.onchange = function () { post("/api/groups/" + s.dataset.g + "/update", {kind: s.value}).then(function () { go("groups"); }).catch(fail); }; });
    document.querySelectorAll("a.gd").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); var dsc = prompt("Description of group " + a.dataset.g + ":", a.dataset.d); if (dsc !== null) { post("/api/groups/" + a.dataset.g + "/update", {description: dsc}).then(function () { go("groups"); }).catch(fail); } }; });
    document.querySelectorAll("a.rn").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); var n = prompt("New name for group " + a.dataset.g + ":", a.dataset.g); if (n && n !== a.dataset.g) { post("/api/groups/" + a.dataset.g + "/rename", {to: n}).then(function () { go("groups"); }).catch(fail); } }; });
  });
};
PAGES.versions = function () {
  return get("/api/configs").then(function (cs) {
    var h = "<h1>Configurations</h1>";
    if (can("versions.create")) { h += '<form class="row" id="f"><input name="name" placeholder="configuration name" required><input name="robot_type" placeholder="robot type" required><button>Create</button></form>'; }
    h += cs.map(function (c) {
      return "<h2>" + esc(c.name) + ' <span class="muted">' + esc(c.robot_type) + "</span></h2>" + (c.versions.length ? "<table><tr><th>Version</th><th>State</th><th></th></tr>" + c.versions.map(function (v) {
        return "<tr><td>v" + v.number + "</td><td>" + pill(v.state) + '</td><td><a href="#" class="open" data-v="' + esc(v.id) + '">open</a></td></tr>';
      }).join("") + "</table>" : '<p class="muted">no versions yet</p>') + (can("versions.create") ? '<form class="row nv" data-c="' + esc(c.name) + '"><textarea name="payload" placeholder=\'payload JSON, e.g. {"format":"axondrive.system/1","system":{"motors":[...]}}\'></textarea><input name="notes" placeholder="notes (10+ characters to become a candidate)" style="width:60%"><button>New development version</button></form>' : "");
    }).join("");
    show(h);
    if ($("#f")) { $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/configs", {name: f.name.value, robot_type: f.robot_type.value}).then(function () { go("versions"); }).catch(fail); }; }
    document.querySelectorAll("form.nv").forEach(function (f) { f.onsubmit = function (e) { e.preventDefault(); var p; try { p = JSON.parse(f.payload.value); } catch (x) { return toast("the payload is not valid JSON", true); } post("/api/versions", {config: f.dataset.c, payload: p, notes: f.notes.value}).then(function (r) { openVersion(r.id); }).catch(fail); }; });
    document.querySelectorAll("a.open").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); openVersion(a.dataset.v); }; });
  });
};
function diffTable(rows, types) { return CV.renderDiff(rows, types || {}); }
function openVersion(id) {
  if (!can("versions.read")) { return toast("your role sees the list of versions, not their contents", true); }
  get("/api/versions/" + id).then(function (v) {
    var h = "<h1>" + esc(v.label) + " " + pill(v.state) + '</h1><p class="muted">by ' + esc(v.author) + " on " + esc(v.created.slice(0, 16)) + (v.parent ? ' - forked from <a href="#" id="par">' + esc(v.parent) + "</a>" : "") + (v.decided_by ? " - " + esc(v.state) + " by " + esc(v.decided_by) + " on " + esc(v.decided_at.slice(0, 16)) : "") + "</p><p>" + esc(v.notes) + "</p>";
    h += '<p>hash <code>' + esc(v.payload_hash.slice(0, 16)) + "</code>" + (v.parent ? ' - <a href="#" id="dp">differences from its parent</a>' : "") + "</p><div id='d'></div>";
    var acts = [];
    if (v.state === "development" && can("versions.edit_dev")) { acts.push('<details class="raw"><summary>Edit the raw configuration (developers)</summary><form id="ed"><textarea name="payload">' + esc(JSON.stringify(v.payload, null, 1)) + '</textarea><input name="notes" value="' + esc(v.notes) + '" style="width:60%" placeholder="notes"><button>Save edit (development: no review needed)</button></form></details>'); }
    if (v.state === "candidate" && can("changes.request")) { acts.push('<h2>Request a change</h2><p class="muted">A candidate changes only through a documented, reviewed and approved request.</p><details class="raw"><summary>Edit the raw configuration and submit (developers)</summary><form id="rq"><textarea name="payload">' + esc(JSON.stringify(v.payload, null, 1)) + '</textarea><input name="summary" placeholder="summary" style="width:30%"><input name="rationale" placeholder="rationale (why)" style="width:60%"><button>Submit for review</button></form></details>'); }
    var b = [];
    if (v.state === "development" && can("versions.promote")) { b.push('<button data-to="candidate">Promote to candidate</button>'); }
    if (v.state === "candidate" && can("versions.release")) { b.push('<button data-to="released">Release</button>'); }
    if (v.state === "candidate" && can("versions.promote")) { b.push('<button class="sec" data-to="development">Back to development</button>'); }
    if (v.state === "released" && can("versions.retire")) { b.push('<button class="sec" data-to="retired">Retire</button>'); }
    if (can("versions.create")) { b.push('<button class="sec" id="fork">Fork a new development version</button>'); }
    if (v.state !== "retired" && (can("deploy.dev") || can("deploy.candidate"))) {
      b.push('<span>Deploy to <select id="tk"><option value="robot">robot</option><option value="group">group</option>' + (v.state === "released" ? '<option value="fleet">whole fleet</option>' : "") + '</select> <input id="tn" placeholder="name"> <button id="dep">Deploy</button></span>');
    }
    h += "<p>" + b.join(" ") + "</p>" + acts.join("") + "<h2>Change requests</h2>" + (v.changes.length ? "<table><tr><th>Change</th><th>Status</th><th>By</th><th>Reviewer</th></tr>" + v.changes.map(function (c) { return '<tr><td><a href="#review">' + esc(c.summary) + "</a></td><td>" + pill(c.status) + "</td><td>" + esc(c.author) + "</td><td>" + esc(c.reviewer || "") + "</td></tr>"; }).join("") + "</table>" : '<p class="muted">none</p>');
    h += "<h2>Deployments</h2>" + (v.deployments.length ? "<table><tr><th>Target</th><th>By</th><th>When</th></tr>" + v.deployments.map(function (d) { return "<tr><td>" + esc(d.target_kind) + " " + esc(d.target_name) + "</td><td>" + esc(d.created_by) + "</td><td>" + esc(d.created.slice(0, 16)) + "</td></tr>"; }).join("") + "</table>" : '<p class="muted">none</p>');
    h += "<h2>Configuration</h2>" + CV.render(v.payload) + '<details class="raw"><summary>raw JSON (for developers)</summary><pre>' + esc(JSON.stringify(v.payload, null, 1)) + "</pre></details>";
    show(h);
    if ($("#par")) { $("#par").onclick = function (e) { e.preventDefault(); openVersion(v.parent); }; }
    if ($("#dp")) { $("#dp").onclick = function (e) { e.preventDefault(); get("/api/versions/" + v.parent + "/diff?to=" + v.id).then(function (d) { $("#d").innerHTML = "<h2>" + esc(d.a) + " to " + esc(d.b) + "</h2>" + diffTable(d.changes, CV.motorTypes(v.payload)); }).catch(fail); }; }
    document.querySelectorAll("button[data-to]").forEach(function (bt) { bt.onclick = function () { var to = bt.dataset.to, reason = "", ovr = ""; if (to !== "candidate") { reason = prompt("Reason / release notes:") || ""; } post("/api/versions/" + v.id + "/promote", {to: to, reason: reason}).then(function () { openVersion(v.id); }).catch(function (e) { if (can("admin.override") && /override/.test(e.message)) { ovr = prompt(e.message + "\n\nAdmin override reason (recorded):") || ""; if (ovr) { return post("/api/versions/" + v.id + "/promote", {to: to, reason: reason, override_reason: ovr}).then(function () { openVersion(v.id); }).catch(fail); } } fail(e); }); }; });
    if ($("#fork")) { $("#fork").onclick = function () { post("/api/versions/" + v.id + "/fork", {}).then(function (r) { openVersion(r.id); }).catch(fail); }; }
    if ($("#dep")) { $("#dep").onclick = function () { post("/api/versions/" + v.id + "/deploy", {target_kind: $("#tk").value, target_name: $("#tn").value}).then(function () { toast("deployment created"); openVersion(v.id); }).catch(fail); }; }
    if ($("#ed")) { $("#ed").onsubmit = function (e) { e.preventDefault(); var p; try { p = JSON.parse(e.target.payload.value); } catch (x) { return toast("not valid JSON", true); } post("/api/versions/" + v.id, {payload: p, notes: e.target.notes.value}).then(function () { toast("saved"); openVersion(v.id); }).catch(fail); }; }
    if ($("#rq")) { $("#rq").onsubmit = function (e) { e.preventDefault(); var p; try { p = JSON.parse(e.target.payload.value); } catch (x) { return toast("not valid JSON", true); } post("/api/versions/" + v.id + "/request", {payload: p, summary: e.target.summary.value, rationale: e.target.rationale.value}).then(function () { toast("submitted for review"); go("review"); }).catch(fail); }; }
  }).catch(fail);
}
PAGES.review = function () {
  stopLive();
  if (!can("changes.view")) { show("<h1>Review</h1><p class='muted'>Your role does not see reviews.</p>"); return Promise.resolve(); }
  return Promise.all([get("/api/reviews"), get("/api/robots"), get("/api/groups")]).then(function (res) {
    var rs = res[0], robots = res[1], groups = res[2].filter(function (g) { return g.kind === "testing" || g.kind === "production"; }), pend = rs.filter(function (r) { return r.status === "pending"; }), past = rs.filter(function (r) { return r.status !== "pending"; });
    var row = function (r) {
      return '<tr class="open" data-k="review" data-a="' + esc(r.id) + '"><td><b>' + esc(r.id) + "</b></td><td>" + esc(r.kind.replace("_", " ")) + "</td><td>" + esc(r.title) + "</td><td>" + esc(r.subject) + "</td><td>" + esc(r.requested_by) + "</td><td>" + stampSpan(r.created) + "</td><td>" + (r.status === "pending" ? pill("update_pending") : verdict(r.result)) +
        "</td><td>" + esc(r.reviewer || "") + "</td><td>" + esc(r.review_date || "") + "</td><td>needs " + r.needs + "</td><td>" + (can("changes.review") ? '<button class="sec del" data-r="' + esc(r.id) + '">Delete</button>' : "") + "</td></tr>";
    };
    var head = "<tr><th>Review</th><th>Kind</th><th>Title</th><th>Subject</th><th>Requested by</th><th>Created</th><th>Result</th><th>Reviewer</th><th>Review date</th><th>Authority</th><th></th></tr>";
    show("<h1>Review</h1><p class='muted'>A review puts robots into testing or production, or accepts an AxonDrive configuration change on a candidate. Click a line to open the review form in its own window; a review stays pending until every field is filled and approved is ticked.</p>" +
      (can("groups.manage") ? '<form class="row" id="nr"><span>Request a move:</span> <select name="robots" multiple size="4" style="min-width:160px">' + robots.map(function (r) { return "<option>" + esc(r.id) + "</option>"; }).join("") + '</select> <span>into</span> <select name="group">' + groups.map(function (g) { return '<option value="' + esc(g.name) + '">' + esc(g.name) + " (" + esc(g.kind) + ")</option>"; }).join("") + '</select> <input name="description" placeholder="why (optional)" style="width:280px"><button>Create review</button> <span class="muted">Ctrl-click for several robots. Configuration changes are requested from a candidate on the Configurations page.</span></form>' : "") +
      "<h2>Pending (" + pend.length + ")</h2>" + (pend.length ? "<table class='rows'>" + head + pend.map(row).join("") + "</table>" : "<p class='muted'>none</p>") +
      "<h2>Past reviews (" + past.length + ")</h2>" + (past.length ? "<table class='rows'>" + head + past.map(row).join("") + "</table>" : "<p class='muted'>none</p>") +
      (can("users.manage") ? "<p class='muted'>Reviewers and their authority are managed on the <a href='#users'>Users</a> page: add a reviewer there, give a title and authority 3 (approves development to testing and configuration changes) or 4 (approves testing to production).</p>" : "<p class='muted'>Reviewer authority 3 approves development to testing and configuration changes; 4 approves testing to production (set on the Users page by an admin).</p>"));
    rowClicks();
    if ($("#nr")) { $("#nr").onsubmit = function (e) { e.preventDefault(); var f = e.target; var sel = Array.prototype.map.call(f.robots.selectedOptions, function (o) { return o.value; }); post("/api/reviews", {robots: sel, group: f.group.value, description: f.description.value}).then(function (r) { toast("review " + r.id + " created"); go("review"); }).catch(fail); }; }
    document.querySelectorAll("button.del").forEach(function (b) { b.onclick = function (e) { e.stopPropagation(); if (confirm("Delete review " + b.dataset.r + "?")) { post("/api/reviews/" + b.dataset.r + "/delete").then(function () { go("review"); }).catch(fail); } }; });
  });
};
function viewReview(id) {
  return get("/api/reviews/" + id).then(function (r) {
    var pending = r.status === "pending", d = r.data || {};
    var h = '<div class="monhead"><div class="brand">AxonFleet <span>Review</span></div><div>' + esc(r.id) + " - " + esc(r.kind.replace("_", " ")) + (r.subject ? " - " + esc(r.subject) : "") + " - requested by " + esc(r.requested_by) + " on " + stampSpan(r.created) + " - needs authority " + r.needs + "</div></div>";
    if (r.kind === "robot_move") { var rbs = d.robots || [d.robot]; h += '<div class="subject"><b>Subject:</b> move robot' + (rbs.length > 1 ? "s" : "") + " <b>" + rbs.map(esc).join(", ") + "</b> " + (d.froms ? "from " + rbs.map(function (x) { return esc(d.froms[x] || d.from); }).join(", ") : "from <b>" + esc(d.from) + "</b>") + " (" + esc(d.from_kind) + ") into <b>" + esc(d.to) + "</b> (" + esc(d.to_kind) + ")</div>"; }
    if (r.change) { h += '<div class="subject"><b>Subject:</b> AxonDrive configuration change to <b>' + esc(r.change.version_label) + "</b> " + pill(r.change.state) + "</div>" + CV.renderDiff(r.change.diff, {}); }
    h += '<div class="rform"><table class="cfg"><tr><th>Review ID</th><td>' + esc(r.id) + '</td></tr><tr><th>Review date</th><td><input id="rd" type="date" value="' + esc(r.review_date || new Date().toISOString().slice(0, 10)) + '"' + (pending ? "" : " disabled") + '></td></tr>' +
      '<tr><th>Reviewer</th><td>' + esc(pending ? ME.username : (r.reviewer || "")) + '</td></tr><tr><th>Review title</th><td><input id="rt" style="width:100%" value="' + esc(r.title || "") + '"' + (pending ? "" : " disabled") + '></td></tr>' +
      '<tr><th>Review description</th><td><textarea id="rdesc" style="min-height:90px"' + (pending ? "" : " disabled") + ">" + esc(r.description || "") + '</textarea></td></tr>' +
      '<tr><th>Review result</th><td><label><input type="radio" name="rr" value="PASS"' + (r.result === "PASS" ? " checked" : "") + (pending ? "" : " disabled") + '> PASS</label> &nbsp; <label><input type="radio" name="rr" value="FAIL"' + (r.result === "FAIL" ? " checked" : "") + (pending ? "" : " disabled") + '> FAIL (REJECTED)</label></td></tr>' +
      '<tr><th>Review reason</th><td><input id="rreason" style="width:100%" value="' + esc(r.reason || "") + '" placeholder="PASS: filled in as &quot;review accepted&quot;; FAIL: say why"' + (pending ? "" : " disabled") + '></td></tr>' +
      '<tr><th>Approved</th><td><label><input type="checkbox" id="rok"' + (pending ? "" : " checked disabled") + '> I have reviewed this and approve the result above as complete</label></td></tr></table>' +
      (pending ? '<p><button id="rsub">Submit review</button> <span class="muted">unsubmitted or incomplete reviews stay pending</span></p>' : "<p class='ok'>Review complete: " + esc(r.result) + " by " + esc(r.reviewer) + " on " + esc(r.review_date) + "</p>") + "</div>";
    show(h);
    document.querySelectorAll('input[name=rr]').forEach(function (x) { x.onchange = function () { if (x.value === "PASS" && !$("#rreason").value) { $("#rreason").value = "review accepted"; } if (x.value === "FAIL" && $("#rreason").value === "review accepted") { $("#rreason").value = ""; } }; });
    if (pending) { $("#rsub").onclick = function () { var res = document.querySelector('input[name=rr]:checked'); post("/api/reviews/" + r.id + "/complete", {title: $("#rt").value, description: $("#rdesc").value, result: res ? res.value : "", reason: $("#rreason").value, approved: $("#rok").checked, review_date: $("#rd").value}).then(function () { toast("review complete"); viewReview(r.id); if (window.opener && !window.opener.closed) { try { window.opener.location.hash = "#review"; } catch (e) {} } }).catch(fail); }; }
  }).catch(fail);
}
PAGES.changes = PAGES.review;
PAGES.deployments = function () {
  if (!can("deployments.view")) { show("<h1>Deployments</h1><p class='muted'>Your role does not see deployments.</p>"); return Promise.resolve(); }
  return get("/api/deployments").then(function (ds) {
    show("<h1>Deployments</h1><table><tr><th>Version</th><th>Target</th><th>By</th><th>When</th><th>Robots</th><th>Note</th></tr>" + ds.map(function (d) {
      return "<tr><td>" + esc(d.label) + " " + pill(d.state) + "</td><td>" + esc(d.target_kind) + " " + esc(d.target_name) + "</td><td>" + esc(d.created_by) + "</td><td>" + esc(d.created.slice(0, 16)) + "</td><td>" + Object.keys(d.counts).map(function (k) { return pill(k) + " " + d.counts[k]; }).join(" ") + "</td><td>" + esc(d.note) + "</td></tr>";
    }).join("") + "</table>");
  });
};
PAGES.audit = function () {
  return Promise.all([get("/api/audit?limit=300"), get("/api/conflicts")]).then(function (a) {
    show("<h1>Audit trail</h1>" + (a[1].length ? "<h2 class='bad'>Conflicts</h2><table><tr><th>Event</th><th>By</th><th>What</th><th>Why it was not applied</th></tr>" + a[1].map(function (c) { return "<tr><td>" + esc(c.event_id) + "</td><td>" + esc(c.actor) + "</td><td>" + esc(c.type) + "</td><td>" + esc(c.reason) + "</td></tr>"; }).join("") + "</table>" : "") +
      "<table><tr><th>Time</th><th>Who</th><th>What</th><th>Details</th><th>Origin</th></tr>" + a[0].map(function (e) { return "<tr><td>" + esc(e.ts.slice(0, 19).replace("T", " ")) + "</td><td>" + esc(e.actor) + "</td><td>" + esc(e.type) + "</td><td>" + esc(JSON.stringify(e.payload)) + "</td><td class='muted'>" + esc(e.origin) + "</td></tr>"; }).join("") + "</table>");
  });
};
PAGES.users = function () {
  return Promise.all([get("/api/users"), get("/api/reviewers")]).then(function (res) {
    var us = res[0], RV = {}; res[1].forEach(function (x) { RV[x.username] = x; });
    show("<h1>Users</h1>" + (ME.warnings && ME.warnings.length ? '<div class="banner">' + esc(ME.warnings.join("; ")) + '</div>' : "") +
      "<p>Change a password: <input id='pwu' placeholder='user name' value='" + esc(ME.username) + "'> <input id='pwp' type='password' placeholder='new password (8+)'> <button id='pwb' class='sec'>Change</button></p><form class='row' id='f'><input name='username' placeholder='user name' required><input name='password' type='password' placeholder='password' required><select name='role'>" + INFO.roles.map(function (r) { return '<option value="' + r + '">' + esc(INFO.labels[r]) + "</option>"; }).join("") + "</select><button>Create</button></form>" +
      "<table><tr><th>User</th><th>Title</th><th>Role</th><th>Review authority</th><th>Active</th><th>Since</th></tr>" + us.map(function (u) { var rv = RV[u.username] || {}; return "<tr><td>" + esc(u.username) + "</td><td><input class='rt' data-u='" + esc(u.username) + "' value='" + esc(rv.title || "") + "' placeholder='title'></td><td><select class='role' data-u='" + esc(u.username) + "'>" + INFO.roles.map(function (r) { return '<option value="' + r + '"' + (r === u.role ? " selected" : "") + ">" + esc(INFO.labels[r]) + "</option>"; }).join("") + "</select></td><td><select class='ra' data-u='" + esc(u.username) + "'>" + [1, 2, 3, 4].map(function (a) { return '<option value="' + a + '"' + (a === rv.authority ? " selected" : "") + ">" + a + " - " + ["view only", "view, change", "view, design approve", "view, release approve"][a - 1] + "</option>"; }).join("") + "</select></td><td><input type='checkbox' class='act' data-u='" + esc(u.username) + "'" + (u.active ? " checked" : "") + "></td><td>" + esc(u.created.slice(0, 10)) + "</td></tr>"; }).join("") + "</table>" +
      "<p class='muted'>Review authority: 3 approves development to testing moves and configuration changes; 4 approves testing to production.</p>" +
      "<p class='muted'>View only: the fleet, groups and the list of versions. View: parameter values, diffs, changes, deployments and the audit trail. Limited edit: development versions, change requests, deployments to robots in a development group. Manager: review, promote, release, deploy, robots and groups. Admin: users, sync, policy, overrides.</p>");
    $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/users", {username: f.username.value, password: f.password.value, role: f.role.value}).then(function () { go("users"); }).catch(fail); };
    $("#pwb").onclick = function () { post("/api/users/" + $("#pwu").value, {password: $("#pwp").value}).then(function () { toast("password changed"); return get("/api/me"); }).then(function (me) { ME = me; go("users"); }).catch(fail); };
    document.querySelectorAll("select.role").forEach(function (s) { s.onchange = function () { post("/api/users/" + s.dataset.u, {role: s.value}).then(function () { toast("role changed"); }).catch(function (e) { fail(e); go("users"); }); }; });
    document.querySelectorAll("input.act").forEach(function (c) { c.onchange = function () { post("/api/users/" + c.dataset.u, {active: c.checked}).then(function () { toast("saved"); }).catch(function (e) { fail(e); go("users"); }); }; });
    document.querySelectorAll("select.ra").forEach(function (sel) { sel.onchange = function () { var t = document.querySelector('input.rt[data-u="' + sel.dataset.u + '"]'); post("/api/reviewers/" + sel.dataset.u, {authority: +sel.value, title: t ? t.value : null}).then(function () { toast("authority saved"); }).catch(fail); }; });
    document.querySelectorAll("input.rt").forEach(function (inp) { inp.onchange = function () { var a = document.querySelector('select.ra[data-u="' + inp.dataset.u + '"]'); post("/api/reviewers/" + inp.dataset.u, {authority: a ? +a.value : 1, title: inp.value}).then(function () { toast("title saved"); }).catch(fail); }; });
  });
};
PAGES.settings = function () {
  stopLive();
  return get("/api/prefs").then(function (p) {
    show("<h1>Settings</h1><p class='muted'>How the pages look for you (" + esc(ME.username) + "). Saved on the fleet host, so they follow you to any browser.</p>" +
      "<h2>Dashboard</h2><p><label><input type='radio' name='dash' value='summary'" + (p.dashboard === "summary" ? " checked" : "") + "> <b>Summary</b>: one box per fleet with the number of robots</label></p>" +
      "<p><label><input type='radio' name='dash' value='detail'" + (p.dashboard === "detail" ? " checked" : "") + "> <b>Detail</b>: bigger boxes, the total on top and the number of robots of each type below</label></p>");
    document.querySelectorAll("input[name=dash]").forEach(function (r) { r.onchange = function () { post("/api/prefs", {dashboard: r.value}).then(function () { toast("saved"); }).catch(fail); }; });
  });
};
PAGES.sync = function () {
  return Promise.all([get("/api/sync/status"), get("/api/policy")]).then(function (a) {
    var s = a[0];
    show("<h1>Sync and policy</h1><p>This node: <b>" + esc(s.node) + "</b>. Peer: " + (s.peer ? "<code>" + esc(s.peer) + "</code>" : "<span class='muted'>none configured (python -m axonfleet peer URL SECRET)</span>") + "</p>" +
      (s.last ? "<p>Last sync: " + esc(new Date(s.last.ts * 1000).toLocaleString()) + " - pushed " + s.last.pushed + ", pulled " + s.last.pulled + ", rejected " + s.last.rejected + "</p>" : "<p class='muted'>never synced</p>") +
      (s.chain_problems.length ? "<p class='bad'>Event chain problems: " + esc(s.chain_problems.join("; ")) + "</p>" : "<p class='ok'>The event chain verifies.</p>") +
      "<p>Heads: " + esc(JSON.stringify(s.heads)) + "</p>" + (s.configured ? "<button id='now'>Sync now</button>" : "") +
      "<h2>Policy</h2><p><label><input type='checkbox' id='can'" + (a[1].require_canary ? " checked" : "") + "> A candidate must complete a testing deployment before it is released</label></p>");
    if ($("#now")) { $("#now").onclick = function () { post("/api/sync/now").then(function (r) { toast("pushed " + r.pushed + ", pulled " + r.pulled + ", rejected " + r.rejected); go("sync"); }).catch(fail); }; }
    $("#can").onchange = function () { post("/api/policy", {require_canary: $("#can").checked}).then(function () { toast("policy saved"); }).catch(fail); };
  });
};

/* ---------------------------------------------------------------- tests: the report repository */
function verdict(o) { o = (o || "").toUpperCase(); return '<span class="pill ' + (o === "PASS" ? "in_sync" : (o === "RUNNING" ? "update_pending" : "failed")) + '">' + esc(o || "?") + "</span>"; }
PAGES.tests = function () {
  var robot = (location.hash.split("?")[1] || "").replace("robot=", "");
  var draw = function () {
    return get("/api/tests" + (robot ? "?robot=" + encodeURIComponent(robot) : "")).then(function (ts) {
      show("<h1>Tests" + (robot ? " of " + esc(robot) : "") + '</h1><p class="muted">Every test run on an imported robot, newest first; the list refreshes itself. Click a line to open the report in its own window.</p>' +
        (ts.length ? "<table class='rows'><tr><th>ID</th><th>Verdict</th><th>Robot</th><th>DUT</th><th>Test</th><th>Test version</th><th>Start</th><th>Stop</th><th>Log</th><th>Analysis</th><th>Notes</th></tr>" + ts.map(function (t) {
          return '<tr class="open" data-k="test" data-a="' + esc(t.id) + '"><td><b>' + esc(t.uid) + "</b></td><td>" + verdict(t.outcome) + "</td><td>" + esc(t.robot) + "</td><td>" + esc(t.dut) + (t.serial ? " " + esc(t.serial) : "") + "</td><td>" + esc(t.test_id) + " <span class='muted'>" + esc(t.name) + "</span></td><td>" + esc(t.version) + "</td><td>" + stampSpan(t.started || t.ts) + "</td><td>" + stampSpan(t.ended) + "</td><td>" + (t.log_uid ? lnk("log", t.session, t.robot, t.log_uid) : "") + "</td><td>" + t.motors.map(function (m) { return lnk("analysis", t.id, m, m); }).join(", ") + "</td><td>" + esc(t.notes) + "</td></tr>";
        }).join("") + "</table>" : '<p class="muted">no test results yet - run a test on an imported AxonDrive</p>'));
      rowClicks(); xlinks();
    });
  };
  listTimer(draw); return draw();
};
function rowClicks() { document.querySelectorAll("tr.open").forEach(function (r) { r.onclick = function () { openWindow(r.dataset.k, r.dataset.a, r.dataset.b); }; }); }
PAGES.analysis = function () {
  var robot = (location.hash.split("?")[1] || "").replace("robot=", "");
  var draw = function () {
    return get("/api/analyses" + (robot ? "?robot=" + encodeURIComponent(robot) : "")).then(function (as) {
      show("<h1>Analysis" + (robot ? " of " + esc(robot) : "") + '</h1><p class="muted">Every recorded motor of every test, newest first. Click a line to open the signals and the analysis in its own window.</p>' +
        (as.length ? "<table class='rows'><tr><th>ID</th><th>Start</th><th>End</th><th>Robot</th><th>Motor</th><th>Test</th><th>Verdict</th><th>Samples</th><th>Tracking error (max)</th><th>Test report</th><th>Log</th><th>Recording</th></tr>" + as.map(function (a) {
          var tr = Object.keys(a.tracking).map(function (k) { return esc(a.tracking[k].label.replace(" tracking error", "")) + " " + (+a.tracking[k].max_abs).toPrecision(3) + " " + esc(a.tracking[k].unit); }).join("<br>");
          return '<tr class="open" data-k="analysis" data-a="' + esc(a.test) + '" data-b="' + esc(a.motor) + '"><td><b>' + esc(a.uid) + "</b></td><td>" + stampSpan(a.started) + "</td><td>" + stampSpan(a.ended) + "</td><td>" + esc(a.robot) + "</td><td>" + esc(a.motor) + "</td><td>" + esc(a.test_id) + "</td><td>" + verdict(a.outcome) + "</td><td>" + (a.samples != null ? a.samples + (a.rate_hz ? " at " + a.rate_hz + " Hz" : "") : '<span class="muted">50 Hz copy</span>') + "</td><td>" + (tr || '<span class="muted">-</span>') + "</td><td>" + lnk("test", a.test, "", a.test_uid) + "</td><td>" + (a.log_uid ? lnk("log", a.session, a.robot, a.log_uid) : "") + "</td><td class='muted'>" + esc((a.file || "").split("/").pop()) + "</td></tr>";
        }).join("") + "</table>" : '<p class="muted">no recordings yet</p>'));
      rowClicks(); xlinks();
    });
  };
  listTimer(draw); return draw();
};
function viewTest(id) {
  return get("/api/tests/" + id).then(function (t) {
    var r = t.report, o = (r.outcome || "").toUpperCase(), bg = o === "PASS" ? "#6FC58B" : (o === "FAIL" ? "#E85555" : "#F2A03D");
    var h = '<div class="result" style="background:' + bg + '"><div class="brand">AxonDrive <span>Test Result</span></div><div class="big">' + esc(o || "?") + "</div>" +
      "<div class='line'><b>" + esc(r.test_id) + "</b>  " + esc(r.name) + "</div><div class='line'>DUT: " + esc(r.dut ? r.dut.name : "") + (r.dut && r.dut.part_number ? "  P/N " + esc(r.dut.part_number) : "") + (r.dut && r.dut.serial ? "  " + esc(r.dut.serial) : "") +
      "</div><div class='line'>Robot " + esc(t.robot) + "   started " + esc(r.started || "") + (r.duration_s != null ? "   " + r.duration_s + " s" : "") + (t.report_file ? "   report " + esc(t.report_file) : "") + "</div></div>";
    if (r.description) { h += "<p>" + esc(r.description) + "</p>"; }
    h += "<h2>Progress</h2><table class='prog'><tr><th>#</th><th>STEP</th><th>STATUS</th><th>START</th><th>END</th><th>DETAIL</th></tr>" + (r.steps || []).map(function (s) {
      var st = (s.status || "").toLowerCase();
      return '<tr class="st-' + esc(st) + '"><td>' + (s.index + 1) + "</td><td>" + esc(s.label) + "</td><td class='stat'>" + esc(st) + "</td><td>" + esc(s.t_start_s == null ? "" : s.t_start_s) + "</td><td>" + esc(s.t_end_s == null ? "" : s.t_end_s) + "</td><td>" + esc(s.detail) + "</td></tr>";
    }).join("") + "</table>";
    var an = t.analysis || {}, motors = Object.keys(an).filter(function (k) { return an[k] && an[k].signals; });
    if (motors.length) {
      h += "<h2>Analysis</h2>";
      motors.forEach(function (mk) {
        var a = an[mk], tr = a.tracking || {};
        h += "<h3>" + esc(mk) + ' <span class="muted">' + a.samples + " samples, " + (+a.duration_s).toFixed(1) + " s" + (a.rate_hz ? " at " + a.rate_hz + " Hz" : "") + "</span></h3>";
        var tk = Object.keys(tr);
        if (tk.length) { h += '<table class="cfg"><tr><th>Tracking</th><th>Max error</th><th>RMS error</th><th>Mean</th><th>Units</th></tr>' + tk.map(function (k) { return "<tr><td>" + esc(tr[k].label) + '</td><td><b>' + (+tr[k].max_abs).toPrecision(4) + "</b></td><td>" + (+tr[k].rms).toPrecision(4) + "</td><td>" + (+tr[k].mean).toPrecision(3) + "</td><td>" + esc(tr[k].unit) + "</td></tr>"; }).join("") + "</table>"; }
        var sig = a.signals, cats = {};
        Object.keys(sig).forEach(function (k) { var c = sig[k].category + " - " + sig[k].group; (cats[c] = cats[c] || []).push(k); });
        h += '<div class="cfgcols">' + Object.keys(cats).sort().map(function (c) {
          return "<div><h4>" + esc(c) + '</h4><table class="cfg"><tr><th>Signal</th><th>Min</th><th>Max</th><th>Mean</th><th>RMS</th><th>P-P</th><th>Units</th></tr>' + cats[c].sort().map(function (k) { var x = sig[k]; return "<tr><td>" + esc(x.label) + "</td><td>" + (+x.min).toPrecision(4) + "</td><td>" + (+x.max).toPrecision(4) + "</td><td>" + (+x.mean).toPrecision(4) + "</td><td>" + (+x.rms).toPrecision(4) + "</td><td>" + (+x.p2p).toPrecision(4) + "</td><td>" + esc(x.unit) + "</td></tr>"; }).join("") + "</table></div>";
        }).join("") + "</div>";
      });
    }
    var fl = t.files_local || {}, fnames = t.files || {};
    var links = [];
    ["report_txt", "report_csv", "report_json", "analysis"].forEach(function (k) { if (fl[k]) { links.push('<a href="#" class="rf" data-w="' + k + '">' + esc(fnames[k].split("/").pop()) + "</a>"); } });
    Object.keys(fnames.monitor || {}).forEach(function (mk) { if ((fl.monitor || {})[mk]) { links.push('<a href="#" class="rf" data-w="monitor" data-m="' + esc(mk) + '">' + esc(fnames.monitor[mk].split("/").pop()) + "</a>"); } });
    if (links.length) { h += "<h2>Files on this machine</h2><p>" + links.join(" &nbsp; ") + '</p><pre id="filebox" style="display:none;max-height:360px"></pre>'; }
    var relparts = [];
    if (t.log_uid) { relparts.push("Log " + lnk("log", t.session, t.robot, t.log_uid)); }
    Object.keys(Object.assign({}, t.analysis || {}, t.monitor || {})).sort().forEach(function (m) { relparts.push("Analysis " + lnk("analysis", t.id, m, m)); });
    h = h.replace('<div class="result"', related(relparts) + '<div class="result"');
    show(h); xlinks();
    document.querySelectorAll("a.rf").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); get("/api/tests/" + t.id + "/file?which=" + a.dataset.w + (a.dataset.m ? "&motor=" + encodeURIComponent(a.dataset.m) : "")).then(function (r) { var b = $("#filebox"); b.style.display = "block"; b.textContent = r.path + "\n\n" + (r.text.length > 200000 ? r.text.slice(0, 200000) + "\n... (" + r.text.length + " characters)" : r.text); }).catch(fail); }; });
    if (mons.length) {
      var parsed = {};
      var parse = function (k) { if (!parsed[k]) { var lines = t.monitor[k].split("\n"), head = lines[0].split(","), cols = {}; head.forEach(function (c) { cols[c] = []; }); lines.slice(1).forEach(function (l) { if (!l) { return; } l.split(",").forEach(function (v, i) { cols[head[i]].push(v === "" ? NaN : +v); }); }); parsed[k] = {head: head, cols: cols}; } return parsed[k]; };
      var chosen = {};
      var draw = function () {
        var d = parse($("#mon").value), c = $("#plot"), ctx = c.getContext("2d"), W = c.width, H = c.height, t0 = d.cols.t_s;
        ctx.clearRect(0, 0, W, H); ctx.font = "12px sans-serif";
        var names = d.head.slice(1).filter(function (n) { return chosen[n]; });
        var lab = function (n) { var a = (t.analysis || {})[$("#mon").value]; return (a && a.signals && a.signals[n]) ? a.signals[n].label + (a.signals[n].unit ? " [" + a.signals[n].unit + "]" : "") : n; };
        $("#sigs").innerHTML = d.head.slice(1).map(function (n) { return '<label style="margin-right:8px" title="' + esc(n) + '"><input type="checkbox" class="sig" data-n="' + esc(n) + '"' + (chosen[n] ? " checked" : "") + "> " + esc(lab(n)) + "</label>"; }).join("");
        document.querySelectorAll("input.sig").forEach(function (cb) { cb.onchange = function () { chosen[cb.dataset.n] = cb.checked; draw(); }; });
        if (!names.length) { ctx.fillStyle = "#888"; ctx.fillText("tick a signal", 20, 30); $("#plotnote").textContent = t0.length + " samples at 50 Hz, " + (t0[t0.length - 1] || 0).toFixed(1) + " s"; return; }
        var pal = ["#0b7285", "#2b8a3e", "#e8590c", "#862e9c", "#c92a2a", "#1864ab", "#5f3dc4", "#495057"], band = (H - 20) / names.length, tmax = t0[t0.length - 1] || 1;
        names.forEach(function (n, i) {
          var ys = d.cols[n], lo = Infinity, hi = -Infinity; ys.forEach(function (y) { if (y === y) { lo = Math.min(lo, y); hi = Math.max(hi, y); } }); if (hi === lo) { hi = lo + 1; }
          var y0 = 10 + i * band, col = pal[i % pal.length]; ctx.strokeStyle = "#ccc"; ctx.strokeRect(60, y0, W - 70, band - 6);
          ctx.fillStyle = col; ctx.fillText(lab(n) + "  [" + lo.toPrecision(4) + " .. " + hi.toPrecision(4) + "]", 64, y0 + 12);
          ctx.strokeStyle = col; ctx.beginPath(); var started = false;
          for (var j = 0; j < ys.length; j++) { if (ys[j] !== ys[j]) { started = false; continue; } var x = 60 + (t0[j] / tmax) * (W - 70), y = y0 + band - 6 - ((ys[j] - lo) / (hi - lo)) * (band - 10); if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); } }
          ctx.stroke();
        });
        ctx.fillStyle = "#888"; ctx.fillText("0 s", 60, H - 2); ctx.fillText(tmax.toFixed(1) + " s", W - 50, H - 2);
      };
      $("#mon").onchange = draw; draw();
    }
  }).catch(fail);
}

function viewAnalysis(id, motor) {
  return Promise.all([get("/api/tests/" + id), SIGCAT.ready]).then(function (res) {
    var t = res[0], r = t.report, an = t.analysis || {}, a = an[motor] || {}, mons = Object.keys(t.monitor || {}).filter(function (k) { return t.monitor[k]; }).sort();
    var RAW = false;
    var driveOf = function (m) { var x = an[m]; return (x && x.signals && Object.keys(x.signals).some(function (k) { return /^(m|m\/s|N|N\/m)$/.test(x.signals[k].unit || ""); })) ? "linear" : "rotary"; };
    var desc = function (m, n) { var d = SIGCAT.describe(n, driveOf(m)); var x = an[m]; if (x && x.signals && x.signals[n] && x.signals[n].label) { d.label = x.signals[n].label; d.unit = x.signals[n].unit || d.unit; d.category = x.signals[n].category || d.category; d.group = x.signals[n].group || d.group; } return d; };
    var labOf = function (m, n) { var d = desc(m, n); return (mons.length > 1 ? m + ": " : "") + (RAW ? n : d.label + (d.unit ? " [" + d.unit + "]" : "")); };
    var relA = ["Test report " + lnk("test", t.id, "", t.uid)]; if (t.log_uid) { relA.push("Log " + lnk("log", t.session, t.robot, t.log_uid)); }
    mons.forEach(function (m) { if (m !== motor) { relA.push("Analysis " + lnk("analysis", t.id, m, m)); } });
    var h = related(relA) + '<div class="monhead"><div class="brand">AxonDrive <span>Monitor</span></div><div>' + esc(motor) + " - " + esc(r.test_id) + " " + verdict(r.outcome) + " - robot " + esc(t.robot) + " - " + esc(r.started || "") +
      (a.samples ? " - " + a.samples + " samples, " + (+a.duration_s).toFixed(1) + " s at " + a.rate_hz + " Hz (plot from the 50 Hz copy)" : "") + "</div></div>";
    var tr = a.tracking || {}, tk = Object.keys(tr);
    if (tk.length) { h += '<table class="cfg"><tr><th>Tracking error</th><th>Max</th><th>RMS</th><th>Mean</th><th>Units</th></tr>' + tk.map(function (k) { return "<tr><td>" + esc(tr[k].label.replace(" tracking error", "")) + '</td><td><b>' + (+tr[k].max_abs).toPrecision(4) + "</b></td><td>" + (+tr[k].rms).toPrecision(4) + "</td><td>" + (+tr[k].mean).toPrecision(3) + "</td><td>" + esc(tr[k].unit) + "</td></tr>"; }).join("") + "</table>"; }
    if (!mons.length) { h += "<p class='muted'>no recording was sent with this result</p>"; }
    h += '<div class="monitor"><div class="pickerwrap"><div class="pickhead"><b>Signals to plot</b> <label><input type="checkbox" id="rawn"> raw field names</label></div><div class="picker" id="sigs"></div></div>' +
      '<div class="chart"><div class="zoombar"><button class="sec" id="zi">+</button><button class="sec" id="zo">-</button><button class="sec" id="zr">Fit</button> <span class="muted">wheel over the plot zooms at the cursor; drag or the bar below scrolls</span></div>' +
      '<canvas id="plot" width="1100" height="640"></canvas><input type="range" id="scrollx" min="0" max="1000" value="0" style="width:100%"><p class="muted" id="plotnote"></p></div></div>';
    h += '<h2>Statistics</h2><div id="stats"></div>';
    show(h); xlinks();
    var sig = a.signals || {};
    var statsHtml = function () {
      var cats = {};
      Object.keys(sig).forEach(function (k) { var d = desc(motor, k); var c = d.category + " / " + d.group; (cats[c] = cats[c] || {keys: [], o: SIGCAT.order(d.category, d.group)}).keys.push(k); });
      var names = Object.keys(cats).sort(function (x, y) { return cats[x].o - cats[y].o || x.localeCompare(y); });
      return names.length ? '<div class="cfgcols">' + names.map(function (c) {
        return "<div><h4>" + esc(c) + '</h4><table class="cfg"><tr><th>Signal</th><th>Min</th><th>Max</th><th>Mean</th><th>RMS</th><th>P-P</th><th>Units</th></tr>' + cats[c].keys.sort().map(function (k) { var x = sig[k]; return "<tr><td>" + esc(RAW ? k : desc(motor, k).label) + "</td><td>" + (+x.min).toPrecision(4) + "</td><td>" + (+x.max).toPrecision(4) + "</td><td>" + (+x.mean).toPrecision(4) + "</td><td>" + (+x.rms).toPrecision(4) + "</td><td>" + (+x.p2p).toPrecision(4) + "</td><td>" + esc(desc(motor, k).unit) + "</td></tr>"; }).join("") + "</table></div>";
      }).join("") + "</div>" : "<p class='muted'>no analysis</p>";
    };
    $("#stats").innerHTML = statsHtml();
    if (!mons.length) { $("#rawn").onchange = function () { RAW = $("#rawn").checked; $("#stats").innerHTML = statsHtml(); }; return; }
    /* every motor's recording is loaded; a plotted signal is "motor|field" */
    var data = {}, tmax = 0;
    mons.forEach(function (m) {
      var lines = t.monitor[m].split("\n"), head = lines[0].split(","), cols = {}; head.forEach(function (c) { cols[c] = []; });
      lines.slice(1).forEach(function (l) { if (!l) { return; } l.split(",").forEach(function (v, i) { cols[head[i]].push(v === "" ? NaN : +v); }); });
      data[m] = {head: head.slice(1), cols: cols}; var tt = cols.t_s || []; tmax = Math.max(tmax, tt[tt.length - 1] || 0);
    });
    tmax = tmax || 1;
    var chosen = {}, view = {a: 0, b: tmax};
    ["actuator__position__fxp_rad", "cmd:cmd__actuator__position__rad", "actuator__velocity__fxp_radps"].forEach(function (n) { if (data[motor].cols[n]) { chosen[motor + "|" + n] = true; } });
    if (!Object.keys(chosen).length) { data[motor].head.slice(0, 2).forEach(function (n) { chosen[motor + "|" + n] = true; }); }
    var pick = function () {
      $("#sigs").innerHTML = mons.map(function (m) {
        var groups = {};
        data[m].head.forEach(function (n) { var d = desc(m, n); ((groups[d.category] = groups[d.category] || {})[d.group] = groups[d.category][d.group] || []).push(n); });      // every recorded field, rotary or linear, telemetry or command
        var cats = Object.keys(groups).sort(function (x, y) { return SIGCAT.order(x, "") - SIGCAT.order(y, ""); });
        return "<div class='motor'><div class='mname'>" + esc(m) + " <span class='muted'>" + esc(driveOf(m)) + "</span></div>" + cats.map(function (c) { var gs = Object.keys(groups[c]).sort(function (x, y) { return SIGCAT.order(c, x) - SIGCAT.order(c, y); }); return "<div class='cat'><div class='cname'>" + esc(c) + "</div>" + gs.map(function (g) { return (g ? "<div class='gname'>" + esc(g) + "</div>" : "") + groups[c][g].sort().map(function (n) { var key = m + "|" + n, d = desc(m, n); return '<label title="' + esc(RAW ? d.label : n) + '"><input type="checkbox" class="sig" data-k="' + esc(key) + '"' + (chosen[key] ? " checked" : "") + "> " + esc(RAW ? n : d.label + (d.unit ? " [" + d.unit + "]" : "")) + "</label>"; }).join(""); }).join("") + "</div>"; }).join("") + "</div>";
      }).join("");
      document.querySelectorAll("input.sig").forEach(function (cb) { cb.onchange = function () { chosen[cb.dataset.k] = cb.checked; draw(); }; });
    };
    var syncScroll = function () { var span = view.b - view.a, room = Math.max(0, tmax - span); var sx = $("#scrollx"); sx.disabled = room <= 0; sx.value = room > 0 ? Math.round(view.a / room * 1000) : 0; };
    var draw = function () {
      var c = $("#plot"), ctx = c.getContext("2d"), W = c.width, H = c.height, sel = Object.keys(chosen).filter(function (k) { return chosen[k]; });
      ctx.fillStyle = "#14181c"; ctx.fillRect(0, 0, W, H); ctx.font = "12px monospace";
      $("#plotnote").textContent = tmax.toFixed(1) + " s total; showing " + view.a.toFixed(2) + " to " + view.b.toFixed(2) + " s"; syncScroll();
      if (!sel.length) { ctx.fillStyle = "#8a949b"; ctx.fillText("tick a signal on the left", 20, 30); return; }
      var pal = ["#3bc9db", "#69db7c", "#ffa94d", "#da77f2", "#ff8787", "#74c0fc", "#9775fa", "#adb5bd"], band = (H - 24) / sel.length, span = view.b - view.a || 1, X0 = 70, XW = W - 80;
      var xOf = function (tt) { return X0 + (tt - view.a) / span * XW; };
      sel.forEach(function (key, i) {
        var m = key.split("|")[0], n = key.slice(m.length + 1), ys = data[m].cols[n] || [], t0 = data[m].cols.t_s || [], lo = Infinity, hi = -Infinity;
        for (var j = 0; j < ys.length; j++) { if (t0[j] >= view.a && t0[j] <= view.b && ys[j] === ys[j]) { lo = Math.min(lo, ys[j]); hi = Math.max(hi, ys[j]); } }
        if (hi === lo || lo === Infinity) { lo = isFinite(lo) ? lo - 0.5 : 0; hi = lo + 1; }
        var y0 = 8 + i * band, col = pal[i % pal.length];
        ctx.strokeStyle = "#262c33"; ctx.strokeRect(X0, y0, XW, band - 6);
        for (var gx = 1; gx < 10; gx++) { ctx.beginPath(); ctx.moveTo(X0 + gx * XW / 10, y0); ctx.lineTo(X0 + gx * XW / 10, y0 + band - 6); ctx.stroke(); }
        ctx.fillStyle = col; ctx.fillText(labOf(m, n), X0 + 4, y0 + 13); ctx.fillStyle = "#8a949b"; ctx.fillText(hi.toPrecision(4), 2, y0 + 12); ctx.fillText(lo.toPrecision(4), 2, y0 + band - 10);
        ctx.save(); ctx.beginPath(); ctx.rect(X0, y0, XW, band - 6); ctx.clip();
        ctx.strokeStyle = col; ctx.lineWidth = 1.5; ctx.beginPath(); var started = false;
        for (var k2 = 0; k2 < ys.length; k2++) { if (t0[k2] < view.a - span / XW || t0[k2] > view.b + span / XW) { continue; } if (ys[k2] !== ys[k2]) { started = false; continue; } var x = xOf(t0[k2]), y = y0 + band - 8 - ((ys[k2] - lo) / (hi - lo)) * (band - 20); if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); } }
        ctx.stroke(); ctx.restore(); ctx.lineWidth = 1;
      });
      ctx.fillStyle = "#8a949b"; ctx.fillText(view.a.toFixed(2) + " s", X0, H - 4); ctx.fillText(view.b.toFixed(2) + " s", W - 70, H - 4);
    };
    var zoom = function (factor, atFrac) { var span = view.b - view.a, ns = Math.max(0.05, Math.min(tmax, span * factor)), anchor = view.a + span * atFrac; view.a = Math.max(0, anchor - ns * atFrac); view.b = Math.min(tmax, view.a + ns); view.a = Math.max(0, view.b - ns); draw(); };
    var pan = function (dt) { var span = view.b - view.a, na = Math.max(0, Math.min(tmax - span, view.a + dt)); view.a = na; view.b = na + span; draw(); };
    var cv = $("#plot");
    cv.onwheel = function (e) { e.preventDefault(); var rect = cv.getBoundingClientRect(), frac = Math.max(0, Math.min(1, ((e.clientX - rect.left) / rect.width * cv.width - 70) / (cv.width - 80))); if (e.shiftKey) { pan((e.deltaY > 0 ? 1 : -1) * (view.b - view.a) * 0.1); } else { zoom(e.deltaY > 0 ? 1.25 : 0.8, frac); } };
    var dragX = null; cv.onmousedown = function (e) { dragX = e.clientX; }; window.onmouseup = function () { dragX = null; };
    cv.onmousemove = function (e) { if (dragX === null) { return; } var rect = cv.getBoundingClientRect(); pan(-(e.clientX - dragX) / rect.width * (view.b - view.a) * (cv.width / (cv.width - 80))); dragX = e.clientX; };
    $("#scrollx").oninput = function () { var span = view.b - view.a, room = Math.max(0, tmax - span); view.a = room * (+this.value / 1000); view.b = view.a + span; draw(); };
    $("#zi").onclick = function () { zoom(0.5, 0.5); }; $("#zo").onclick = function () { zoom(2, 0.5); }; $("#zr").onclick = function () { view = {a: 0, b: tmax}; draw(); };
    $("#rawn").onchange = function () { RAW = $("#rawn").checked; pick(); draw(); $("#stats").innerHTML = statsHtml(); };
    pick(); draw();
  }).catch(fail);
}
function viewLog(session, robot) {
  return Promise.all([get("/api/logs?limit=2000&session=" + encodeURIComponent(session) + (robot ? "&robot=" + encodeURIComponent(robot) : "")), get("/api/sessions")]).then(function (res) {
    var ls = res[0], sess = res[1].filter(function (x) { return x.session === session; })[0], relL = [];
    ((sess && sess.tests) || []).forEach(function (t) { relL.push("Test " + lnk("test", t.id, "", t.test_id + " " + (t.outcome || ""))); t.motors.forEach(function (m) { relL.push("Analysis " + lnk("analysis", t.id, m, t.test_id + "/" + m)); }); });
    ls.reverse();
    show(related(relL) + '<div class="monhead"><div class="brand">AxonDrive <span>Status Log</span></div><div>session ' + esc(session) + (ls.length ? " - robot " + esc(ls[0].robot) + " - " + ls.length + " lines, " + stampSpan(ls[0].ts) + " to " + stampSpan(ls[ls.length - 1].ts) : "") + "</div></div>" +
      '<p><input id="lf" placeholder="filter lines (regular expression)" style="width:320px"> <span class="muted">Ctrl+A then Ctrl+C copies the log</span></p><pre class="statuslog" id="sl"></pre>');
    xlinks();
    var render = function () { var q = $("#lf").value, rx = null; try { rx = q ? new RegExp(q, "i") : null; } catch (e) { rx = null; } $("#sl").innerHTML = ls.filter(function (l) { return !rx || rx.test(l.line); }).map(function (l) { return rx ? esc(l.line).replace(new RegExp(rx.source, "gi"), function (m) { return "<mark>" + esc(m) + "</mark>"; }) : esc(l.line); }).join("\n"); };
    $("#lf").oninput = render; render();
  }).catch(fail);
}

/* ---------------------------------------------------------------- logs: every AxonDrive session, searchable */
PAGES.logs = function () {
  var st = {q: "", robot: "", rows: [], file: 0, occ: 0, lines: null};
  var rxOf = function () { try { return st.q ? new RegExp(st.q, "gi") : null; } catch (e) { toast("bad regular expression: " + e.message, true); return null; } };
  var listHtml = function (rows, robots) {
    return "<h1>Logs</h1>" +
      '<div class="searchbar">Search <input id="lq" value="' + esc(st.q) + '" placeholder="regular expression, e.g. fault|estop or t_R00[1-3]" style="width:360px"> robot <select id="lr"><option value="">all</option>' + robots.map(function (r) { return "<option" + (r === st.robot ? " selected" : "") + ">" + esc(r) + "</option>"; }).join("") + '</select> <button id="lgo">Search</button> ' +
      (st.q ? '<button class="sec" id="lclr">Clear</button> <span class="muted">' + rows.length + " session(s) match</span>" : '<span class="muted">every session, newest first</span>') + "</div>" +
      '<div id="preview"></div>' +
      (rows.length ? "<table class='rows'><tr><th>ID</th><th>Start</th><th>End</th><th>Robot</th><th>Lines</th><th>Tests</th><th>Analysis</th>" + (st.q ? "<th>Matches</th>" : "") + "</tr>" + rows.map(function (x, i) {
        var tl = (x.tests || []).map(function (t) { return lnk("test", t.id, "", t.test_id + " " + (t.outcome || "")); }).join(", ");
        var al = (x.tests || []).map(function (t) { return t.motors.map(function (m) { return lnk("analysis", t.id, m, t.test_id + "/" + m); }).join(", "); }).filter(Boolean).join(", ");
        return '<tr class="open' + (st.q && i === st.file ? " cur" : "") + '" data-k="log" data-a="' + esc(x.session) + '" data-b="' + esc(x.robot) + '"><td><b>' + esc(x.uid) + "</b></td><td>" + stampSpan(x.first) + "</td><td>" + stampSpan(x.last) + "</td><td>" + esc(x.robot) + "</td><td>" + x.lines + "</td><td>" + tl + "</td><td>" + al + "</td>" + (st.q ? "<td>" + x.matches + "</td>" : "") + "</tr>";
      }).join("") + "</table>" : "<p class='muted'>" + (st.q ? "no session matches" : "no sessions yet") + "</p>") +
      "<p class='muted'>Click a session to open its Status Log in its own window.</p>";
  };
  var hl = function (line, rx) { return esc(line).replace(new RegExp(rx.source, "gi"), function (m) { return "<mark>" + esc(m) + "</mark>"; }); };
  var preview = function () {
    var box = $("#preview"); if (!st.q || !st.rows.length) { box.innerHTML = ""; return Promise.resolve(); }
    var row = st.rows[st.file];
    return get("/api/logs?limit=5000&session=" + encodeURIComponent(row.session) + "&robot=" + encodeURIComponent(row.robot)).then(function (ls) {
      ls.reverse(); var rx = rxOf(); if (!rx) { return; }
      var hits = []; ls.forEach(function (l, i) { if (new RegExp(rx.source, "i").test(l.line)) { hits.push(i); } });
      if (st.occ >= hits.length) { st.occ = 0; } if (st.occ < 0) { st.occ = hits.length - 1; }
      box.innerHTML = '<div class="pvhead"><span><button class="sec" id="pf">&lt;&lt;</button> file ' + (st.file + 1) + " of " + st.rows.length + ' <button class="sec" id="nf">&gt;&gt;</button></span>' +
        '<span><b>' + esc(row.uid) + "</b> " + esc(row.robot) + " " + stampSpan(row.first) + "</span>" +
        '<span><button class="sec" id="po">&lt;</button> match ' + (hits.length ? st.occ + 1 : 0) + " of " + hits.length + ' <button class="sec" id="no">&gt;</button> <button class="sec" id="openfull">Open</button></span></div>' +
        '<pre class="statuslog pv" id="pv">' + ls.map(function (l, i) { return '<span id="L' + i + '"' + (i === hits[st.occ] ? ' class="curline"' : "") + ">" + hl(l.line, rx) + "</span>"; }).join("\n") + "</pre>";
      var cur = document.getElementById("L" + hits[st.occ]); if (cur) { cur.scrollIntoView({block: "center"}); }
      $("#pf").onclick = function () { st.file = (st.file - 1 + st.rows.length) % st.rows.length; st.occ = 0; redraw(); };
      $("#nf").onclick = function () { st.file = (st.file + 1) % st.rows.length; st.occ = 0; redraw(); };
      $("#po").onclick = function () { st.occ -= 1; preview(); };
      $("#no").onclick = function () { st.occ += 1; preview(); };
      $("#openfull").onclick = function () { openWindow("log", row.session, row.robot); };
    });
  };
  var redraw = function () {
    return get("/api/logs/search?q=" + encodeURIComponent(st.q) + "&robot=" + encodeURIComponent(st.robot)).then(function (rows) {
      st.rows = rows; if (st.file >= rows.length) { st.file = 0; }
      return get("/api/sessions").then(function (ss) {
        var robots = {}, byS = {}; ss.forEach(function (x) { robots[x.robot] = 1; byS[x.session] = x; });
        rows.forEach(function (r) { if (byS[r.session]) { r.tests = byS[r.session].tests; } });
        var keep = document.activeElement && document.activeElement.id === "lq" ? $("#lq").value : null;
        show(listHtml(rows, Object.keys(robots).sort()));
        if (keep !== null) { $("#lq").value = keep; $("#lq").focus(); }
        rowClicks(); xlinks();
        var run = function () { st.q = $("#lq").value; st.robot = $("#lr").value; st.file = 0; st.occ = 0; redraw().catch(fail); };
        $("#lgo").onclick = run; $("#lq").onkeydown = function (e) { if (e.key === "Enter") { run(); } }; $("#lr").onchange = run;
        if ($("#lclr")) { $("#lclr").onclick = function () { st.q = ""; st.file = 0; redraw().catch(fail); }; }
        return preview();
      });
    }).catch(fail);
  };
  stopLive(); LIVE_TIMER = setInterval(function () { if (PAGE === "logs" && !st.q) { redraw(); } }, 5000);
  return redraw();
};
start();
