"""Configuration payloads: a canonical hash, a flat view of every value, and a diff between two payloads.

A payload is any JSON object (AxonDrive's system configuration is wrapped by axondrive_io.py). Lists of objects that carry an "id" are
keyed by that id, so the motor ML_001 is the same motor in both versions whatever its position. Only the standard library is used.
"""
import hashlib
import json


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(payload) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def flatten(obj, prefix=""):
    """{"a.b.c": value, ...}: every leaf of the payload under a dotted path."""
    out = {}
    if isinstance(obj, dict):
        for k in sorted(obj):
            out.update(flatten(obj[k], prefix + "." + str(k) if prefix else str(k)))
    elif isinstance(obj, list):
        keyed = obj and all(isinstance(x, dict) and "id" in x for x in obj)
        for i, x in enumerate(obj):
            key = str(x["id"]) if keyed else "[%d]" % i
            out.update(flatten(x, prefix + "." + key if prefix else key))
        if not obj:
            out[prefix] = []
    else:
        out[prefix] = obj
    return out


def diff(a, b):
    """The changes from payload a to payload b: [{"path", "old", "new", "kind": changed|added|removed}], sorted by path."""
    fa, fb = flatten(a or {}), flatten(b or {})
    rows = []
    for p in sorted(set(fa) | set(fb)):
        if p not in fb:
            rows.append({"path": p, "old": fa[p], "new": None, "kind": "removed"})
        elif p not in fa:
            rows.append({"path": p, "old": None, "new": fb[p], "kind": "added"})
        elif canonical(fa[p]) != canonical(fb[p]):
            rows.append({"path": p, "old": fa[p], "new": fb[p], "kind": "changed"})
    return rows
