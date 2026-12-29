"""Build bench/real_votes.json (+ bench/tables/<id>.json replay tables) from the live feedback file and
the live timing logs. READ-ONLY inputs, copied off the server first:
  scp root@<live>:/var/lib/addify/data/feedback.jsonl  /tmp/fb.jsonl
  scp root@<live>:/var/log/addify/tlog.jsonl* /tmp/tl/
  python3 bench/build_votes.py --feedback /tmp/fb.jsonl --tlogs /tmp/tl --days 14
Truth: a right vote with a crown -> that crown; a right vote on the song card -> that song, no crown;
a pick -> the picked upload; a wrong vote -> bench/truth_notes.json (hand-verified ground truth, see
references/accuracy.md), else unknown. The table is the live scan's own Shazam answers per (offset,
rate) window for the last scan before the vote (text only, no audio)."""
import argparse, glob, gzip, json, os, re, time

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--feedback", required=True)
ap.add_argument("--tlogs", required=True)
ap.add_argument("--days", type=float, default=14)
ap.add_argument("--notes", default=os.path.join(HERE, "truth_notes.json"))
a = ap.parse_args()


def key(u):
    m = re.search(r"instagram\.com/(?:reel|reels|p)/([A-Za-z0-9_-]+)", u or "")
    if m:
        return "ig:" + m.group(1)
    m = re.search(r"tiktok\.com/(?:t/)?([A-Za-z0-9_-]+)/?", u or "")
    if m:
        return "tt:" + m.group(1)
    return u


def clean_url(u):
    return u.split("?")[0] if "instagram.com" in u else u


rows = []
for p in sorted(glob.glob(os.path.join(a.tlogs, "tlog.jsonl*"))):
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        for l in f:
            try:
                rows.append(json.loads(l))
            except Exception:
                pass
rows.sort(key=lambda r: r.get("t", 0))
scans, open_ = [], {}
for i, r in enumerate(rows):
    if r.get("stage") == "request_start":
        open_[key(r.get("url"))] = i
    elif r.get("stage") == "request_done" and key(r.get("url")) in open_:
        scans.append((key(r.get("url")), open_.pop(key(r.get("url"))), i))
fb = [json.loads(l) for l in open(a.feedback) if l.strip()]
now = max(r["ts"] for r in fb)
notes = json.load(open(a.notes)) if os.path.exists(a.notes) else {}
clips = {}
for r in fb:
    if r["ts"] < now - a.days * 86400 or r["verdict"] not in ("right", "wrong", "pick"):
        continue
    clips.setdefault(key(r["url"]), []).append(r)
out = []
os.makedirs(os.path.join(HERE, "tables"), exist_ok=True)
for k, vs in clips.items():
    picks = [v for v in vs if v["verdict"] == "pick"]
    last = picks[-1] if picks else vs[-1]
    v = last["verdict"]
    if v == "right" and last.get("crown_url"):
        truth = {"known": True, "crown_urls": [last["crown_url"]], "how": "right vote on this crown"}
    elif v == "right":
        song = re.sub(r"\s*\((?:normal speed|as posted|(?:slowed|sped up)[^)]*)\)\s*$", "",
                      last.get("crown_title") or last.get("guess_song") or "")
        truth = {"known": True, "song": song or last.get("guess_song"), "crown_urls": [],
                 "how": "right vote on the song card (no crown)"}
    elif v == "pick":
        truth = {"known": True, "crown_urls": [last["pick_url"]], "how": "the voter picked this upload"}
    else:
        n = notes.get(k) or {}
        truth = {"known": bool(n.get("known")), "crown_urls": n.get("crown_urls") or [],
                 "how": n.get("how") or "unknown: no verified upload yet"}
    if notes.get(k, {}).get("why_missed"):
        truth["why_missed"] = notes[k]["why_missed"]
    cid = k.replace(":", "_")
    sc = [s for s in scans if s[0] == k and rows[s[1]]["t"] <= last["ts"] + 5]
    tab = {}
    if sc:
        _, i0, i1 = sc[-1]
        for r in rows[i0:i1 + 1]:
            if r.get("stage") != "shazam_probe" or r.get("off") is None or r.get("rate") is None:
                continue
            kk = "%.2f|%.3f" % (float(r["off"]), float(r["rate"]))
            if r.get("hit"):
                ans = {"matched": True, "reason": "match", "title": r.get("title"), "artist": r.get("artist"),
                       "shazam_id": r.get("sid"), "frequency_skew": r.get("fskew"),
                       "web_url": "https://www.shazam.com/track/%s?timeSkew=%s" % (r.get("sid"), r.get("tskew")),
                       "t_total": 0.5}
                if r.get("moff") is not None:
                    ans["offset_seconds"] = r["moff"]
                tab[kk] = ans
            else:
                tab.setdefault(kk, {"matched": False, "reason": "no_match", "t_total": 0.5})
    if tab:
        json.dump(tab, open(os.path.join(HERE, "tables", cid + ".json"), "w"), indent=0)
    out.append({"id": cid, "url": clean_url(last["url"]), "vote": v,
                "voted": time.strftime("%Y-%m-%d", time.gmtime(last["ts"])),
                "live_crown": last.get("crown_title"), "live_crown_url": last.get("crown_url") or None,
                "truth": truth, "table": bool(tab)})
json.dump({"built": time.strftime("%Y-%m-%d"), "days": a.days, "clips": out},
          open(os.path.join(HERE, "real_votes.json"), "w"), indent=1, ensure_ascii=False)
print(len(out), "clips;", sum(1 for c in out if c["truth"]["known"]), "with known truth;",
      sum(1 for c in out if c["table"]), "with a replay table")
