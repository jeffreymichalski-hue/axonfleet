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
    return get("/api/me").then(function (me) { ME = me; CSRF = me.csrf; nav(); go(location.hash.slice(1).split("?")[0] || PAGE); }, loginPage);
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
  var items = [["dashboard", "Dashboard"], ["robots", "Robots"], ["groups", "Groups"], ["versions", "Configurations"], ["changes", "Changes"], ["deployments", "Deployments"]];
  if (can("deployments.view")) { items.push(["tests", "Tests"]); }
  if (can("audit.view")) { items.push(["logs", "Logs"], ["audit", "Audit"]); }
  if (can("users.manage")) { items.push(["users", "Users"], ["sync", "Sync"]); }
  $("#nav").innerHTML = items.map(function (i) { return '<a href="#' + i[0] + '" data-p="' + i[0] + '">' + i[1] + "</a>"; }).join("");
  $("#who").innerHTML = esc(ME.username) + " (" + esc(INFO.labels[ME.role]) + ")" + (ME.read_only ? " - read-only host" : "") + ' <button class="sec" id="out">Sign out</button>';
  $("#out").onclick = function () { post("/api/logout").then(function () { ME = null; CSRF = null; loginPage(); }); };
}
function go(p) { PAGE = p; if (p !== "dashboard") { stopLive(); } document.querySelectorAll("#nav a").forEach(function (a) { a.className = a.dataset.p === p ? "on" : ""; }); (PAGES[p] || PAGES.dashboard)().catch(fail); }
window.addEventListener("hashchange", function () { if (ME) { go(location.hash.slice(1).split("?")[0] || "dashboard"); } });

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
    return get("/api/dashboard").then(function (d) {
      var s = d.sync, cards = [["Robots", d.robots], ["Alerts", d.alert_counts.alert, d.alert_counts.alert ? "bad" : "ok"], ["Warnings", d.alert_counts.warning, d.alert_counts.warning ? "warn" : ""], ["In sync", s.in_sync || 0, "ok"],
        ["Drift", s.drift || 0, s.drift ? "bad" : ""], ["Open changes", d.open_changes, d.open_changes ? "warn" : ""], ["Candidates", d.versions.candidate || 0], ["Released", d.versions.released || 0]];
      show("<h1>Fleet <span class='muted' style='font-size:13px'>live, refreshes every 5 s</span></h1>" + (ME.read_only ? '<div class="banner">Read-only view: changes are made on the fleet host and arrive here by sync.</div>' : "") +
        '<div class="cards">' + cards.map(function (c) { return '<div class="card"><span class="muted">' + c[0] + '</span><b class="' + (c[2] || "") + '">' + c[1] + "</b></div>"; }).join("") + "</div>" +
        "<h2>Warnings and alerts</h2>" + alertsHtml(d.alerts) + "<h2>Live activity</h2>" + liveHtml(d.live) +
        '<p class="muted">Node ' + esc(d.node) + " - " + d.events + " events - canary required before release: " + (d.policy.require_canary ? "yes" : "no") + "</p>");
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
    }).join("") + "</table><p class='muted'>Where a version may go is decided by groups: development versions to lab groups, candidates to canary and lab groups, released versions anywhere.</p>";
    show(h);
    if ($("#f")) { $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/robots", {id: f.id.value, type: f.type.value}).then(function (r) { show("<h1>Robot registered</h1><p>Its key, shown once. Put it in the robot's agent command:</p><pre>" + esc(r.key) + "</pre><button id='b'>Back</button>"); $("#b").onclick = function () { go("robots"); }; }).catch(fail); }; }
    if ($("#scan")) { $("#scan").onclick = function () {
      $("#found").innerHTML = '<p class="muted">listening ...</p>';
      post("/api/scan", {seconds: 4}).then(function (r) {
        var f = r.found;
        if (!f.length) { $("#found").innerHTML = '<p class="warn">Nothing heard. Is AxonDrive running on the same network (it announces every 3 s)?</p>'; return; }
        $("#found").innerHTML = '<table><tr><th></th><th>Robot</th><th>Type</th><th>Configuration</th><th>Motors</th><th>Address</th><th></th></tr>' + f.map(function (b) {
          return '<tr><td>' + (b.known ? '' : '<input type="checkbox" class="imp" data-id="' + esc(b.id) + '" checked>') + '</td><td><b>' + esc(b.id) + '</b>' + (b.simulator ? ' <span class="pill">simulator</span>' : '') + '</td><td>' + esc(b.type) + '</td><td>' + esc(b.config) + '</td><td>' + esc(b.motors) + '</td><td>' + esc(b.addr) + '</td><td>' + (b.known ? '<span class="ok">in the fleet</span>' : '<span class="warn">new</span>') + '</td></tr>';
        }).join('') + '</table><p>Put new robots in group <select id="grp"><option>lab</option><option>canary</option><option>production</option></select> <button id="imp">Import new robots</button></p>';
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
    if (m) { h += '<form class="row" id="f"><input name="name" placeholder="name" required><select name="kind"><option>lab</option><option>canary</option><option>production</option><option>other</option></select><input name="description" placeholder="description"><button>Create</button></form>'; }
    h += "<table><tr><th>Group</th><th>Kind</th><th>Description</th><th>Members</th>" + (m ? "<th></th>" : "") + "</tr>" + gs.map(function (g) {
      return "<tr><td><b>" + esc(g.name) + "</b></td><td>" + pill(g.kind) + "</td><td>" + esc(g.description) + "</td><td>" + g.members.map(function (r) { return esc(r) + (m ? ' <a href="#" data-g="' + esc(g.name) + '" data-r="' + esc(r) + '" class="rm">x</a>' : ""); }).join(", ") +
        "</td>" + (m ? '<td><select data-g="' + esc(g.name) + '" class="add"><option value="">add robot ...</option>' + rs.filter(function (r) { return g.members.indexOf(r.id) < 0; }).map(function (r) { return "<option>" + esc(r.id) + "</option>"; }).join("") + "</select></td>" : "") + "</tr>";
    }).join("") + "</table><p class='muted'>Development versions deploy to lab groups only; candidates to canary and lab groups; released versions anywhere.</p>";
    show(h);
    if ($("#f")) { $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/groups", {name: f.name.value, kind: f.kind.value, description: f.description.value}).then(function () { go("groups"); }).catch(fail); }; }
    document.querySelectorAll("select.add").forEach(function (s) { s.onchange = function () { if (s.value) { post("/api/groups/" + s.dataset.g + "/add", {robot: s.value}).then(function () { go("groups"); }).catch(fail); } }; });
    document.querySelectorAll("a.rm").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); post("/api/groups/" + a.dataset.g + "/remove", {robot: a.dataset.r}).then(function () { go("groups"); }).catch(fail); }; });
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
    h += "<p>" + b.join(" ") + "</p>" + acts.join("") + "<h2>Change requests</h2>" + (v.changes.length ? "<table><tr><th>Change</th><th>Status</th><th>By</th><th>Reviewer</th></tr>" + v.changes.map(function (c) { return '<tr><td><a href="#changes">' + esc(c.summary) + "</a></td><td>" + pill(c.status) + "</td><td>" + esc(c.author) + "</td><td>" + esc(c.reviewer || "") + "</td></tr>"; }).join("") + "</table>" : '<p class="muted">none</p>');
    h += "<h2>Deployments</h2>" + (v.deployments.length ? "<table><tr><th>Target</th><th>By</th><th>When</th></tr>" + v.deployments.map(function (d) { return "<tr><td>" + esc(d.target_kind) + " " + esc(d.target_name) + "</td><td>" + esc(d.created_by) + "</td><td>" + esc(d.created.slice(0, 16)) + "</td></tr>"; }).join("") + "</table>" : '<p class="muted">none</p>');
    h += "<h2>Configuration</h2>" + CV.render(v.payload) + '<details class="raw"><summary>raw JSON (for developers)</summary><pre>' + esc(JSON.stringify(v.payload, null, 1)) + "</pre></details>";
    show(h);
    if ($("#par")) { $("#par").onclick = function (e) { e.preventDefault(); openVersion(v.parent); }; }
    if ($("#dp")) { $("#dp").onclick = function (e) { e.preventDefault(); get("/api/versions/" + v.parent + "/diff?to=" + v.id).then(function (d) { $("#d").innerHTML = "<h2>" + esc(d.a) + " to " + esc(d.b) + "</h2>" + diffTable(d.changes, CV.motorTypes(v.payload)); }).catch(fail); }; }
    document.querySelectorAll("button[data-to]").forEach(function (bt) { bt.onclick = function () { var to = bt.dataset.to, reason = "", ovr = ""; if (to !== "candidate") { reason = prompt("Reason / release notes:") || ""; } post("/api/versions/" + v.id + "/promote", {to: to, reason: reason}).then(function () { openVersion(v.id); }).catch(function (e) { if (can("admin.override") && /override/.test(e.message)) { ovr = prompt(e.message + "\n\nAdmin override reason (recorded):") || ""; if (ovr) { return post("/api/versions/" + v.id + "/promote", {to: to, reason: reason, override_reason: ovr}).then(function () { openVersion(v.id); }).catch(fail); } } fail(e); }); }; });
    if ($("#fork")) { $("#fork").onclick = function () { post("/api/versions/" + v.id + "/fork", {}).then(function (r) { openVersion(r.id); }).catch(fail); }; }
    if ($("#dep")) { $("#dep").onclick = function () { post("/api/versions/" + v.id + "/deploy", {target_kind: $("#tk").value, target_name: $("#tn").value}).then(function () { toast("deployment created"); openVersion(v.id); }).catch(fail); }; }
    if ($("#ed")) { $("#ed").onsubmit = function (e) { e.preventDefault(); var p; try { p = JSON.parse(e.target.payload.value); } catch (x) { return toast("not valid JSON", true); } post("/api/versions/" + v.id, {payload: p, notes: e.target.notes.value}).then(function () { toast("saved"); openVersion(v.id); }).catch(fail); }; }
    if ($("#rq")) { $("#rq").onsubmit = function (e) { e.preventDefault(); var p; try { p = JSON.parse(e.target.payload.value); } catch (x) { return toast("not valid JSON", true); } post("/api/versions/" + v.id + "/request", {payload: p, summary: e.target.summary.value, rationale: e.target.rationale.value}).then(function () { toast("submitted for review"); go("changes"); }).catch(fail); }; }
  }).catch(fail);
}
PAGES.changes = function () {
  if (!can("changes.view")) { show("<h1>Changes</h1><p class='muted'>Your role does not see change requests.</p>"); return Promise.resolve(); }
  return get("/api/changes").then(function (cs) {
    show("<h1>Change requests</h1>" + (cs.length ? cs.map(function (c) {
      return '<div class="card" style="margin-bottom:10px"><b style="font-size:16px">' + esc(c.summary) + "</b> " + pill(c.status) + ' <span class="muted">on ' + esc(c.label) + " by " + esc(c.author) + " " + esc(c.created.slice(0, 16)) + "</span><p>" + esc(c.rationale) + "</p>" +
        (c.reviewer ? '<p class="muted">' + esc(c.status) + " by " + esc(c.reviewer) + ": " + esc(c.comment) + "</p>" : "") + '<div id="d-' + esc(c.id) + '"></div><button class="sec sd" data-c="' + esc(c.id) + '">Show differences</button>' +
        (c.status === "open" && can("changes.review") ? '<button class="rv" data-c="' + esc(c.id) + '" data-d="approve">Approve</button><button class="sec rv" data-c="' + esc(c.id) + '" data-d="reject">Reject</button>' : "") + "</div>";
    }).join("") : '<p class="muted">none</p>'));
    document.querySelectorAll("button.sd").forEach(function (b) { b.onclick = function () { get("/api/changes/" + b.dataset.c + "/diff").then(function (d) { $("#d-" + b.dataset.c).innerHTML = diffTable(d); }).catch(fail); }; });
    document.querySelectorAll("button.rv").forEach(function (b) { b.onclick = function () { var c = prompt(b.dataset.d === "reject" ? "Why is it rejected?" : "Comment (optional):") ; if (c === null) { return; } post("/api/changes/" + b.dataset.c + "/review", {decision: b.dataset.d, comment: c}).then(function () { go("changes"); }).catch(fail); }; });
  });
};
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
  return get("/api/users").then(function (us) {
    show("<h1>Users</h1>" + (ME.warnings && ME.warnings.length ? '<div class="banner">' + esc(ME.warnings.join("; ")) + '</div>' : "") +
      "<p>Change a password: <input id='pwu' placeholder='user name' value='" + esc(ME.username) + "'> <input id='pwp' type='password' placeholder='new password (8+)'> <button id='pwb' class='sec'>Change</button></p><form class='row' id='f'><input name='username' placeholder='user name' required><input name='password' type='password' placeholder='password' required><select name='role'>" + INFO.roles.map(function (r) { return '<option value="' + r + '">' + esc(INFO.labels[r]) + "</option>"; }).join("") + "</select><button>Create</button></form>" +
      "<table><tr><th>User</th><th>Role</th><th>Active</th><th>Since</th></tr>" + us.map(function (u) { return "<tr><td>" + esc(u.username) + "</td><td><select class='role' data-u='" + esc(u.username) + "'>" + INFO.roles.map(function (r) { return '<option value="' + r + '"' + (r === u.role ? " selected" : "") + ">" + esc(INFO.labels[r]) + "</option>"; }).join("") + "</select></td><td><input type='checkbox' class='act' data-u='" + esc(u.username) + "'" + (u.active ? " checked" : "") + "></td><td>" + esc(u.created.slice(0, 10)) + "</td></tr>"; }).join("") + "</table>" +
      "<p class='muted'>View only: the fleet, groups and the list of versions. View: parameter values, diffs, changes, deployments and the audit trail. Limited edit: development versions, change requests, deployments to lab robots. Manager: review, promote, release, deploy, robots and groups. Admin: users, sync, policy, overrides.</p>");
    $("#f").onsubmit = function (e) { e.preventDefault(); var f = e.target; post("/api/users", {username: f.username.value, password: f.password.value, role: f.role.value}).then(function () { go("users"); }).catch(fail); };
    $("#pwb").onclick = function () { post("/api/users/" + $("#pwu").value, {password: $("#pwp").value}).then(function () { toast("password changed"); return get("/api/me"); }).then(function (me) { ME = me; go("users"); }).catch(fail); };
    document.querySelectorAll("select.role").forEach(function (s) { s.onchange = function () { post("/api/users/" + s.dataset.u, {role: s.value}).then(function () { toast("role changed"); }).catch(function (e) { fail(e); go("users"); }); }; });
    document.querySelectorAll("input.act").forEach(function (c) { c.onchange = function () { post("/api/users/" + c.dataset.u, {active: c.checked}).then(function () { toast("saved"); }).catch(function (e) { fail(e); go("users"); }); }; });
  });
};
PAGES.sync = function () {
  return Promise.all([get("/api/sync/status"), get("/api/policy")]).then(function (a) {
    var s = a[0];
    show("<h1>Sync and policy</h1><p>This node: <b>" + esc(s.node) + "</b>. Peer: " + (s.peer ? "<code>" + esc(s.peer) + "</code>" : "<span class='muted'>none configured (python -m axonfleet peer URL SECRET)</span>") + "</p>" +
      (s.last ? "<p>Last sync: " + esc(new Date(s.last.ts * 1000).toLocaleString()) + " - pushed " + s.last.pushed + ", pulled " + s.last.pulled + ", rejected " + s.last.rejected + "</p>" : "<p class='muted'>never synced</p>") +
      (s.chain_problems.length ? "<p class='bad'>Event chain problems: " + esc(s.chain_problems.join("; ")) + "</p>" : "<p class='ok'>The event chain verifies.</p>") +
      "<p>Heads: " + esc(JSON.stringify(s.heads)) + "</p>" + (s.configured ? "<button id='now'>Sync now</button>" : "") +
      "<h2>Policy</h2><p><label><input type='checkbox' id='can'" + (a[1].require_canary ? " checked" : "") + "> A candidate must complete a canary deployment before it is released</label></p>");
    if ($("#now")) { $("#now").onclick = function () { post("/api/sync/now").then(function (r) { toast("pushed " + r.pushed + ", pulled " + r.pulled + ", rejected " + r.rejected); go("sync"); }).catch(fail); }; }
    $("#can").onchange = function () { post("/api/policy", {require_canary: $("#can").checked}).then(function () { toast("policy saved"); }).catch(fail); };
  });
};

/* ---------------------------------------------------------------- tests: the report repository */
function verdict(o) { o = (o || "").toUpperCase(); return '<span class="pill ' + (o === "PASS" ? "in_sync" : (o === "RUNNING" ? "update_pending" : "failed")) + '">' + esc(o || "?") + "</span>"; }
PAGES.tests = function () {
  stopLive();
  var robot = (location.hash.split("?")[1] || "").replace("robot=", "");
  return get("/api/tests" + (robot ? "?robot=" + encodeURIComponent(robot) : "")).then(function (ts) {
    show("<h1>Test results" + (robot ? " of " + esc(robot) : "") + '</h1><p class="muted">Every test run on an imported robot, newest first. Open one for the steps and the recorded signals.</p>' +
      (ts.length ? "<table><tr><th>When</th><th>Robot</th><th>Test</th><th>Name</th><th>DUT</th><th>Verdict</th><th>Duration</th><th>Session</th></tr>" + ts.map(function (t) {
        return "<tr><td>" + esc((t.started || t.ts).slice(0, 19).replace("T", " ")) + "</td><td>" + esc(t.robot) + '</td><td><a href="#" class="tr" data-t="' + esc(t.id) + '">' + esc(t.test_id) + "</a></td><td>" + esc(t.name) + "</td><td>" + esc(t.dut) + (t.serial ? " " + esc(t.serial) : "") + "</td><td>" + verdict(t.outcome) + "</td><td>" + (t.duration_s != null ? t.duration_s + " s" : "") + "</td><td class='muted'>" + esc(t.session) + "</td></tr>";
      }).join("") + "</table>" : '<p class="muted">no test results yet - run a test on an imported AxonDrive</p>'));
    document.querySelectorAll("a.tr").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); openTest(a.dataset.t); }; });
  });
};
function openTest(id) {
  get("/api/tests/" + id).then(function (t) {
    var r = t.report;
    var h = "<h1>" + esc(r.test_id) + " " + verdict(r.outcome) + '</h1><p class="muted">' + esc(r.name) + " - robot " + esc(t.robot) + " - started " + esc(r.started || "") + (r.duration_s != null ? " - " + r.duration_s + " s" : "") + (r.dut ? " - DUT " + esc(r.dut.name) + " " + esc(r.dut.serial || "") : "") + (t.report_file ? " - " + esc(t.report_file) : "") + "</p>";
    if (r.description) { h += "<p>" + esc(r.description) + "</p>"; }
    h += "<h2>Steps</h2><table><tr><th>#</th><th>Step</th><th>Status</th><th>Start</th><th>End</th><th>Detail</th></tr>" + (r.steps || []).map(function (s) {
      return '<tr><td>' + (s.index + 1) + "</td><td>" + esc(s.label) + "</td><td>" + verdict(s.status) + "</td><td>" + esc(s.t_start_s == null ? "" : s.t_start_s) + "</td><td>" + esc(s.t_end_s == null ? "" : s.t_end_s) + "</td><td>" + esc(s.detail) + "</td></tr>";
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
    var mons = Object.keys(t.monitor).filter(function (k) { return t.monitor[k]; });
    h += "<h2>Recorded signals</h2>" + (mons.length ? '<p>Motor <select id="mon">' + mons.map(function (k) { return "<option>" + esc(k) + "</option>"; }).join("") + '</select> Signals <span id="sigs"></span></p><canvas id="plot" width="1200" height="360" style="width:100%;max-width:1200px;background:var(--field);border:1px solid var(--edge)"></canvas><p class="muted" id="plotnote"></p>' : '<p class="muted">no recording was sent with this result</p>');
    h += '<p><a href="#tests">back to the list</a></p>';
    show(h);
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

/* ---------------------------------------------------------------- logs: every AxonDrive session, searchable */
PAGES.logs = function () {
  stopLive();
  var state = {robot: "", q: "", session: ""};
  var render = function () {
    return Promise.all([get("/api/logs?limit=300&robot=" + encodeURIComponent(state.robot) + "&q=" + encodeURIComponent(state.q) + "&session=" + encodeURIComponent(state.session)), get("/api/sessions")]).then(function (a) {
      var ls = a[0], ss = a[1], robots = {}; ss.forEach(function (x) { robots[x.robot] = 1; });
      show("<h1>Session logs</h1><p>Robot <select id=\"lr\"><option value=\"\">all</option>" + Object.keys(robots).sort().map(function (r) { return "<option" + (r === state.robot ? " selected" : "") + ">" + esc(r) + "</option>"; }).join("") +
        '</select> Search <input id="lq" value="' + esc(state.q) + '" placeholder="words that must appear"> Session <select id="ls"><option value="">any</option>' + ss.filter(function (x) { return !state.robot || x.robot === state.robot; }).map(function (x) { return '<option value="' + esc(x.session) + '"' + (x.session === state.session ? " selected" : "") + ">" + esc(x.robot) + " " + esc(x.session) + " (" + x.lines + " lines)</option>"; }).join("") + '</select> <button id="lgo">Show</button></p>' +
        '<p class="muted">Every Status Log line of every imported AxonDrive, newest first (' + ls.length + " shown).</p>" +
        "<table><tr><th>Received</th><th>Robot</th><th>Session</th><th>Line</th></tr>" + ls.map(function (l) { return "<tr><td class='muted'>" + esc(l.ts.slice(0, 19).replace("T", " ")) + "</td><td>" + esc(l.robot) + "</td><td class='muted'>" + esc(l.session) + "</td><td>" + esc(l.line) + "</td></tr>"; }).join("") + "</table>");
      $("#lgo").onclick = function () { state.robot = $("#lr").value; state.q = $("#lq").value; state.session = $("#ls").value; render().catch(fail); };
      $("#lq").onkeydown = function (e) { if (e.key === "Enter") { $("#lgo").onclick(); } };
    });
  };
  return render();
};
start();
