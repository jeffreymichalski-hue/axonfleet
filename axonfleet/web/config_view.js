/* Readable configuration tables for AxonDrive system payloads (format axondrive.system/1): one section per motor with Identity, Limits,
   Home, Manual, Control, Mechanics and Moves tables, then Couplings. Diffs are shown the same way: motor, group, parameter, was, now.
   Other payload formats fall back to a flat path/value table. No JSON is shown unless "raw" is opened. */
"use strict";
var CV = (function () {
  var GROUPS = {limits: "Limits", home: "Home", manual: "Manual", mode_gains: "Control", travel: "Mechanics", couplings: "Couplings"};
  var LABEL = {max_velocity_radps: "Max velocity", max_effort_nm: "Max effort", max_kp: "Max Kp", max_kd: "Max Kd", position_window_rad: "Position window",
    max_motor_current_a: "Max motor current", max_spring_nm: "Max spring torque", min_bus_voltage_v: "Min bus voltage", fast: "Fast speed", slow: "Slow speed",
    slow_zone: "Slow zone", center: "Center speed", ff: "Feed-forward", gravity_nm: "Gravity", gravity_zero_deg: "Gravity zero", search_force: "Search force",
    jog: "Jog step", amplitude: "Amplitude", period_s: "Period", ramp_speed: "Ramp speed", sweep_speed: "Sweep speed", margin: "Margin", kp: "Kp", kd: "Kd",
    plus_limit: "Plus limit", minus_limit: "Minus limit", target: "Target", speed: "Speed", accel: "Acceleration", completion: "Completion", timeout_s: "Timeout",
    tolerance: "Tolerance", ff_torque_nm: "Feed-forward torque", skew: "Allowed skew", hold_on_enable: "Hold on enable", group: "Coupled group", part: "Part",
    type: "Type", name: "Name", id: "Id", working: "Working travel", absolute: "Absolute travel"};
  var UNIT = {_radps: "rad/s", _nm: "N m", _rad: "rad", _a: "A", _v: "V", _s: "s", _deg: "deg", _mm: "mm"};
  function label(k) { return LABEL[k] || k.replace(/_/g, " "); }
  function unit(k, motorType) {
    for (var suf in UNIT) { if (k.endsWith(suf)) { return UNIT[suf]; } }
    if (/^(fast|slow|slow_zone|center|ramp_speed|sweep_speed|speed)$/.test(k)) { return motorType === "linear" ? "mm/s" : "deg/s"; }
    if (/^(jog|amplitude|margin|plus_limit|minus_limit|target|tolerance)$/.test(k)) { return motorType === "linear" ? "mm" : "deg"; }
    if (k === "accel") { return motorType === "linear" ? "mm/s\u00b2" : "deg/s\u00b2"; }
    if (k === "ff" || k === "search_force") { return motorType === "linear" ? "N" : "N m"; }
    if (k === "kp") { return motorType === "linear" ? "N/m" : "N m/rad"; }
    if (k === "kd") { return motorType === "linear" ? "N s/m" : "N m s/rad"; }
    return "";
  }
  function fmt(v) { if (v === null || v === undefined) { return ""; } if (typeof v === "boolean") { return v ? "on" : "off"; } if (typeof v === "number") { return String(+v.toPrecision(6)); } if (typeof v === "object") { return JSON.stringify(v); } return String(v); }
  function table(rows, headers) {
    return '<table class="cfg"><tr>' + headers.map(function (h) { return "<th>" + h + "</th>"; }).join("") + "</tr>" + rows.map(function (r) { return "<tr>" + r.map(function (c) { return "<td>" + c + "</td>"; }).join("") + "</tr>"; }).join("") + "</table>";
  }
  function kv(obj, motorType) {
    return Object.keys(obj).sort().map(function (k) { return [esc(label(k)), esc(fmt(obj[k])), esc(unit(k, motorType))]; });
  }
  function motorSection(m) {
    var t = m.type, h = "<h3>" + esc(m.name || m.id) + ' <span class="muted">' + esc(m.id) + " - " + esc(m.type) + " " + esc(m.part || "") + (m.group ? " - coupled group " + esc(m.group) : "") + "</span></h3>";
    var ident = kv({hold_on_enable: m.hold_on_enable}, t);
    var sections = [["Identity and behavior", ident], ["Limits", kv(m.limits || {}, t)], ["Home", kv(m.home || {}, t)], ["Manual", kv(m.manual || {}, t)],
      ["Control (mode 5 gains)", kv((m.mode_gains || {})["5"] || {}, t)], ["Mechanics (travel)", kv(m.travel || {}, t)]];
    h += '<div class="cfgcols">' + sections.map(function (s) { return s[1].length ? "<div><h4>" + s[0] + "</h4>" + table(s[1], ["Parameter", "Value", "Units"]) + "</div>" : ""; }).join("") + "</div>";
    var moves = m.moves || {};
    var names = Object.keys(moves).sort();
    if (names.length) {
      var keys = {}; names.forEach(function (n) { Object.keys(moves[n]).forEach(function (k) { keys[k] = 1; }); });
      var rows = Object.keys(keys).sort().map(function (k) { return [esc(label(k))].concat(names.map(function (n) { return esc(fmt(moves[n][k])); })).concat([esc(unit(k, t))]); });
      h += "<h4>Moves</h4>" + table(rows, ["Parameter"].concat(names.map(function (n) { return esc(n); })).concat(["Units"]));
    }
    return h;
  }
  function render(payload) {
    var sys = payload && payload.format === "axondrive.system/1" ? payload.system : null;
    if (!sys) { return flat(payload); }
    var h = sys.description ? "<p>" + esc(sys.description) + "</p>" : "";
    h += '<p class="muted">robot type ' + esc(sys.robot || "unknown") + " - " + (sys.motors || []).length + " motor(s)</p>";
    (sys.motors || []).forEach(function (m) { h += motorSection(m); });
    var c = sys.couplings || {};
    if (Object.keys(c).length) {
      h += "<h3>Couplings</h3>" + table(Object.keys(c).sort().map(function (g) { return [esc(g), esc(fmt(c[g].skew)), (sys.motors || []).filter(function (m) { return m.group === g; }).map(function (m) { return esc(m.name || m.id); }).join(", ")]; }), ["Group", "Allowed skew", "Motors"]);
    }
    return h;
  }
  function flat(payload) {
    var rows = [];
    (function walk(o, p) { if (o && typeof o === "object" && !Array.isArray(o)) { Object.keys(o).sort().forEach(function (k) { walk(o[k], p ? p + "." + k : k); }); } else if (Array.isArray(o)) { o.forEach(function (x, i) { walk(x, p + "[" + i + "]"); }); } else { rows.push([esc(p), esc(fmt(o))]); } })(payload, "");
    return table(rows, ["Setting", "Value"]);
  }
  function parsePath(path) {
    /* system.motors.ML_001.limits.max_kp -> {motor, group, param, move} ; system.couplings.A.skew -> {group: Couplings} */
    var p = path.split(".");
    if (p[0] === "system" && p[1] === "motors" && p.length >= 4) {
      var motor = p[2];
      if (p[3] === "moves" && p.length >= 6) { return {motor: motor, group: "Moves", param: p[4] + ": " + label(p[5]), key: p[5]}; }
      if (p[3] === "mode_gains" && p.length >= 6) { return {motor: motor, group: "Control", param: label(p[5]), key: p[5]}; }
      if (p.length >= 5) { return {motor: motor, group: GROUPS[p[3]] || label(p[3]), param: label(p[4]), key: p[4]}; }
      return {motor: motor, group: "Identity", param: label(p[3]), key: p[3]};
    }
    if (p[0] === "system" && p[1] === "couplings") { return {motor: "", group: "Couplings", param: p.slice(2).map(label).join(" "), key: p[p.length - 1]}; }
    return {motor: "", group: p.slice(0, -1).join("."), param: label(p[p.length - 1]), key: p[p.length - 1]};
  }
  function renderDiff(rows, motorTypes) {
    if (!rows.length) { return '<p class="muted">no differences</p>'; }
    var out = rows.map(function (d) { var q = parsePath(d.path); return [esc(q.motor), esc(q.group), esc(q.param), esc(fmt(d.old)), '<b class="val">' + esc(fmt(d.new)) + "</b>", esc(unit(q.key, (motorTypes || {})[q.motor])), esc(d.kind)]; });
    return table(out, ["Motor", "Group", "Parameter", "Was", "Now", "Units", ""]);
  }
  function motorTypes(payload) {
    var t = {}; if (payload && payload.system) { (payload.system.motors || []).forEach(function (m) { t[m.id] = m.type; }); } return t;
  }
  return {render: render, renderDiff: renderDiff, motorTypes: motorTypes};
})();
