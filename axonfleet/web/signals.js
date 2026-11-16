/* The signal catalog of AxonDrive (src/signals.py), from the rules it exports to signal_rules.json: the same categories, groups, labels
   and units on both sides. SIGCAT.describe(name, drive) -> {label, category, group, unit}. */
"use strict";
var SIGCAT = (function () {
  var R = {categories: [], group_order: {}, presets: {}, rules: []}, compiled = [];
  var load = fetch("/static/signal_rules.json").then(function (r) { return r.json(); }).then(function (j) {
    R = j; compiled = j.rules.map(function (x) { return {rx: new RegExp(x.pattern), r: x}; });
  }).catch(function () {});
  function plain(bare) {
    return bare.replace(/__fxp(_[a-z]+)?$|__fxp__|__fxp/g, "").replace(/__(rad|radps|nm|a|v|c|m|mps|n|x|s|ns|mt)$/, "").replace(/__/g, " ").replace(/_/g, " ").trim().replace(/^./, function (c) { return c.toUpperCase(); });
  }
  function describe(name, drive) {
    var source = "telemetry", bare = name;
    if (name.indexOf("cmd:") === 0) { source = "command"; bare = name.slice(4); } else if (name.indexOf("slow:") === 0) { source = "slow"; bare = name.slice(5); }
    for (var i = 0; i < compiled.length; i++) {
      var m = compiled[i].rx.exec(bare);
      if (m) {
        var r = compiled[i].r, lab = r.label ? r.label.replace(/\\1/g, m[1] || "") : plain(bare), cat = r.category, grp = r.group;
        if (source === "command" && cat !== "Command") { lab = "Commanded " + lab.charAt(0).toLowerCase() + lab.slice(1); cat = "Command"; grp = (R.group_order.Command || []).indexOf(grp) >= 0 ? grp : "Mode"; }
        if (source === "slow") { lab += " (slow)"; }
        var applies = r.kinds === "both" || r.kinds === drive;
        return {name: name, label: lab, category: cat, group: grp, unit: drive === "linear" ? r.unit_linear : r.unit_rotary, applies: applies};
      }
    }
    return {name: name, label: plain(bare) + (source === "slow" ? " (slow)" : ""), category: "Status", group: "Other", unit: "", applies: true};
  }
  function order(cat, grp) { var c = R.categories.indexOf(cat), g = (R.group_order[cat] || []).indexOf(grp); return (c < 0 ? 99 : c) * 100 + (g < 0 ? 99 : g); }
  return {ready: load, describe: describe, order: order, categories: function () { return R.categories; }};
})();
