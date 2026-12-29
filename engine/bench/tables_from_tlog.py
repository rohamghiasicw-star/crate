"""Replay tables for bench clips that have none, from a LAB engine's own timing log (a --no-replay
bench run on a lab engine first): python3 bench/tables_from_tlog.py --tlog lab/tlog.jsonl"""
import argparse, json, os, re
HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--tlog", required=True)
ap.add_argument("--set", default=os.path.join(HERE, "real_votes.json"))
a = ap.parse_args()
clips = json.load(open(a.set))["clips"]
want = {c["url"].split("?")[0].rstrip("/"): c["id"] for c in clips
        if not os.path.exists(os.path.join(HERE, "tables", c["id"] + ".json"))}
rows = [json.loads(l) for l in open(a.tlog) if l.strip()]
cur, tabs = None, {}
for r in rows:
    if r.get("stage") == "request_start":
        u = (r.get("url") or "").split("?")[0].rstrip("/")
        cur = want.get(u)
        if cur:
            tabs[cur] = {}
    elif r.get("stage") == "request_done":
        cur = None
    elif cur and r.get("stage") == "shazam_probe" and r.get("off") is not None and r.get("rate") is not None:
        kk = "%.2f|%.3f" % (float(r["off"]), float(r["rate"]))
        if r.get("hit"):
            ans = {"matched": True, "reason": "match", "title": r.get("title"), "artist": r.get("artist"),
                   "shazam_id": r.get("sid"), "frequency_skew": r.get("fskew"),
                   "web_url": "https://www.shazam.com/track/%s?timeSkew=%s" % (r.get("sid"), r.get("tskew")),
                   "t_total": 0.5}
            if r.get("moff") is not None:
                ans["offset_seconds"] = r["moff"]
            tabs[cur][kk] = ans
        else:
            tabs[cur].setdefault(kk, {"matched": False, "reason": "no_match", "t_total": 0.5})
n = 0
for cid, t in tabs.items():
    if t:
        json.dump(t, open(os.path.join(HERE, "tables", cid + ".json"), "w"), indent=0)
        n += 1
print(n, "tables written")
