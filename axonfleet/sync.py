"""Two nodes keep each other up to date by exchanging the events the other lacks (the local Python app and the web host are two nodes).

A request between nodes is signed with a shared secret (HMAC-SHA256 over method, path, time and body) and refused when its time is more
than five minutes off, so a captured request cannot be replayed later. The events themselves are hash-chained, so a peer cannot slip
in a rewritten history: a broken chain is rejected, not merged. Standard library only.
"""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request

SKEW_S = 300


def sign(secret: str, method: str, path: str, ts: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), b"\n".join([method.encode(), path.encode(), ts.encode(), body]), hashlib.sha256).hexdigest()


def check(secret: str, method: str, path: str, ts: str, body: bytes, sig: str) -> bool:
    try:
        if abs(time.time() - float(ts)) > SKEW_S:
            return False
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(sign(secret, method, path, ts, body), sig or "")


def _call(url, secret, node_id, method, path, obj=None, timeout=20):
    body = json.dumps(obj).encode("utf-8") if obj is not None else b""
    ts = "%.3f" % time.time()
    req = urllib.request.Request(url.rstrip("/") + path, data=body if method == "POST" else None, method=method,
                                 headers={"Content-Type": "application/json", "X-AxF-Node": node_id, "X-AxF-Time": ts,
                                          "X-AxF-Sig": sign(secret, method, path, ts, body)})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def sync_with(fleet, url: str, secret: str, timeout=20):
    """Push what the peer lacks, pull what we lack. Returns {"pushed", "pulled", "rejected"}; raises on a network or authentication error."""
    st = fleet.store
    theirs = _call(url, secret, st.node_id, "GET", "/api/sync/heads", timeout=timeout)["heads"]
    out = _call(url, secret, st.node_id, "POST", "/api/sync/push", {"events": st.since(theirs)}, timeout=timeout)
    got = _call(url, secret, st.node_id, "POST", "/api/sync/pull", {"heads": st.heads()}, timeout=timeout)
    res = st.ingest(got["events"])
    st.set_meta("last_sync", json.dumps({"ts": time.time(), "peer": url, "pushed": out.get("new", 0), "pulled": res["new"], "rejected": res["rejected"] + out.get("rejected", 0)}))
    return {"pushed": out.get("new", 0), "pulled": res["new"], "rejected": res["rejected"] + out.get("rejected", 0)}


def status(fleet):
    st = fleet.store
    last = st.meta("last_sync")
    return {"node": st.node_id, "peer": st.meta("peer_url", ""), "configured": bool(st.meta("peer_url") and st.meta("sync_secret")),
            "last": json.loads(last) if last else None, "heads": st.heads(), "chain_problems": st.verify_chain()}
