"""Replay EARLY ORIGINAL (earlyorig.py) against logged live data. Read-only, offline, no Shazam.

    /usr/bin/python3 eval/replay_earlyorig.py TLOG.jsonl [TLOG2.jsonl ...] [--votes feedback.jsonl] [--rows]
                                              [--speedcheck] [--fp X] [--core X]

--speedcheck (fasthit-1219) adds CRATE_EARLY_ORIG_SPEEDCHECK (earlyorig.with_speedcheck) two ways:
  (1) on every hunt's orig_score row (studio check as phase 2 read it), and (2) on every logged
  early_orig row (the /base decision itself: a studio check its signals call pending / late is
  pending, else the same hunt's orig_score reading). The search rows are a PROXY: the titles the
  hunt itself logged (hunt_pool downloaded rows, crown_evidence pool, closest_pick rows); the
  live prefetch rows are not logged, so edit_upload can only fire less here than live, never more.
  Agreement is the live early_orig_check's (_fast_disagrees): where that row exists it is used;
  otherwise a crown or a "closest upload, not crowned" disagrees, and a song-only answer is
  counted as agreeing (an upper bound: its weak / speed-label reasons are not in the tlog).

Copy the logs first (read-only on live):
    scp -i ~/.ssh/addify_server root@161.35.185.80:'/var/log/addify/tlog.jsonl*' .   (gunzip the .gz)
    scp -i ~/.ssh/addify_server root@161.35.185.80:/var/lib/addify/data/feedback.jsonl .

One record per full hunt (scan_path path=full). Rows without a url are joined to their hunt by
the hunt's own clock: phase1_done / named_early log `secs` from the same t0 as scan_path, and
crown_evidence is written ~15 ms before scan_path on the hunt's thread. The early decision is
earlyorig.judge_logged on the hunt's orig_score row (live runs CRATE_FAST_ORIGINAL=measure, so
every hunt has one, taken at the head of phase 2 with up to 3 s for the studio check).

Hunt outcome (what the full hunt answered):
  EDIT   the clip measured slowed / sped (phase-1 label) or an upload with an edit word / a
         different speed was crowned, or a crown in EDIT_CROWNS (hand-checked, no edit word)
  PLAIN  no upload tied to the clip at normal speed (the card is the song), or the plain
         recording crowned at 1.0x
  NOEDIT normal speed, closest upload shown but not crowned (no exact edit found)
"""
import collections
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import earlyorig as EO        # noqa: E402
import fastorig as FO         # noqa: E402

# crowns at 1.0x with no edit word in the title that are NOT the plain recording (hand-checked
# 2026-12-17 from the crown title / uploader; conservative: unsure counts as an edit)
EDIT_CROWNS = {
    "Like him ( Mama I am chasing a ghost) - Tyler the creat",
    "Hellsing Ultimate - runupxnme!! SLASHER // AMV",
    "Silence Cruz",
    "LA MANO 1.9 FT FAVÉ X GUN LEAN - NO STRESS",
    "Don't Let Me Down - The Chainsmokers (Elliot Alderson E",
    "Never Get Used To People - Life Letters - Extended Glit",
    "You can always be thinner",
    "NON MI INNAMORERÒ ELA KE CAVUCADINHA - GORDINHO BOLADO ",
}


def load(paths):
    rows, seen = [], set()
    for p in paths:
        with open(p) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                k = (r.get("t"), r.get("stage"), r.get("url"), r.get("secs"))
                if k in seen:
                    continue
                seen.add(k)
                rows.append(r)
    rows.sort(key=lambda r: r.get("t") or 0)
    return rows


def hunts(rows):
    by = collections.defaultdict(list)
    for r in rows:
        by[r.get("stage")].append(r)
    out = []
    for sp in by["scan_path"]:
        if sp.get("path") != "full":
            continue
        tot = float(sp.get("total") if sp.get("total") is not None else sp.get("secs") or 0)
        h = {"url": sp["url"], "t1": sp["t"], "t0": sp["t"] - tot, "total": tot}

        def anchored(stage):
            best = None
            for r in by[stage]:
                if h["t0"] - 1 <= r["t"] <= h["t1"] + 1 and \
                        abs((r["t"] - r.get("secs", 0)) - h["t0"]) < 0.06:
                    best = r
            return best
        h["p1"] = anchored("phase1_done")
        h["named"] = anchored("named_early")
        o = [r for r in by["orig_score"] if r.get("url") == h["url"]
             and h["t0"] - 1 <= r["t"] <= h["t1"] + 0.01]
        h["orig"] = o[-1] if o else None
        cp = [r for r in by["closest_pick"] if r.get("url") == h["url"]
              and h["t0"] <= r["t"] <= h["t1"] + 0.01]
        h["closest"] = cp[-1] if cp else None
        ce = [r for r in by["crown_evidence"] if h["t1"] - 2.0 <= r["t"] <= h["t1"] + 0.001]
        h["ce"] = ce[-1] if ce else None
        out.append(h)
    return out


def outcome(h):
    v = set((h["orig"] or {}).get("vetoes") or [])
    if "speed_label" in v or "named_at_rate" in v:
        return "EDIT"
    kind = (h["closest"] or {}).get("kind")
    cr = (h["ce"] or {}).get("crown") or []
    if kind == "crown":
        title = cr[4] if len(cr) > 4 else (h["closest"] or {}).get("title") or ""
        vs = cr[3] if len(cr) > 3 else None
        if FO.AUDIO_EDIT.search(title) or title in EDIT_CROWNS:
            return "EDIT"
        try:
            if vs is not None and abs(float(vs) - 1.0) > 0.02:
                return "EDIT"
        except (TypeError, ValueError):
            pass
        return "PLAIN"
    if kind == "song":
        return "PLAIN"
    if kind == "upload":
        return "NOEDIT"
    return "NONE"


def norm(u):
    return (u or "").split("?")[0].split("#")[0].rstrip("/") + "/"


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def _title_of(h, by, rows_all=None):
    """The named song of hunt h: the early name, else a song-only answer's title, else the
    hunt pool's first query."""
    if (h.get("named") or {}).get("title"):
        return h["named"]["title"]
    if (h.get("closest") or {}).get("kind") == "song":
        return h["closest"].get("title") or ""
    for hp in by.get("hunt_pool", []):
        if h["t0"] <= hp["t"] <= h["t1"] and hp.get("queries"):
            return hp["queries"][0]
    return ""


def _proxy_rows(h, by, title):
    """The titles the hunt logged (see --speedcheck): hunt_pool rows of THIS song (its first
    query names it), crown_evidence pool, closest_pick rows."""
    out = []
    k = EO.FO._key(title)
    for hp in by.get("hunt_pool", []):
        if h["t0"] <= hp["t"] <= h["t1"] + 0.01:
            q0 = EO.FO._key((hp.get("queries") or [""])[0])
            if k and q0 and (k in q0 or q0 in k):
                out.extend({"title": r.get("t") or ""} for r in hp.get("rows") or [])
    for r in ((h.get("ce") or {}).get("pool") or []):
        if len(r) > 4:
            out.append({"title": r[4] or ""})
    for r in ((h.get("closest") or {}).get("rows") or []):
        if r:
            out.append({"title": r[0] or ""})
    return out


def _strict(h, chk):
    """True / False / None (unknown: a song-only answer) per the live early_orig_check."""
    c = [r for r in chk if norm(r.get("url")) == norm(h["url"]) and abs(r["t"] - h["t1"]) < 3]
    if c:
        return bool(c[-1].get("agree"))
    k = (h.get("closest") or {}).get("kind")
    if k in ("crown", "upload"):
        return False
    return None if k == "song" else False


def speedcheck_report(rows, H, show=False):
    by = collections.defaultdict(list)
    for r in rows:
        by[r.get("stage")].append(r)
    chk = by["early_orig_check"]
    live4 = {"DhF-C9LuLYM", "Dg27bE-uD5L", "DhGx0k9CPPM", "ZSGbaN2qP"}

    def tally(name, items):
        # items: [(hunt, fire_base, fire_speed)]
        for label, idx in (("base rule", 1), ("+ speed check", 2)):
            f = [it[0] for it in items if it[idx]]
            st = [_strict(h, chk) for h in f]
            yes, no, unk = st.count(True), st.count(False), st.count(None)
            nonedit = sum(1 for h in f if h["oc"] in ("PLAIN", "NOEDIT"))
            l4 = sorted(u for u in live4 if any(u in h["url"] for h in f))
            print("  %-26s %-14s fires %3d | agree (early_orig_check) %d to %d of %d, disagree %d"
                  " | hunt not an edit %d/%d | live failures firing: %s" % (
                      name, label, len(f), yes, yes + unk, len(f), no, nonedit, len(f),
                      ", ".join(l4) or "none"))
    # (1) every hunt's orig_score row
    items = []
    for h in H:
        t = _title_of(h, by)
        d = EO.judge_logged(h["orig"], speedcheck=True, rows=_proxy_rows(h, by, t), title=t)
        h["sc"] = d
        items.append((h, h["eo"]["fire"], d["fire"]))
    print("SPEED CHECK (REF_FP_MIN %.2f, REF_CORE_MIN %.2f, SPEED_TOL %.3f)" % (
        EO.REF_FP_MIN, EO.REF_CORE_MIN, EO.SPEED_TOL))
    tally("(1) orig_score, %d hunts" % len(H), items)
    vc = collections.Counter(v for h in H if h["eo"]["fire"] for v in h["sc"]["signals"]["speedcheck"]["vetoes"])
    print("  speed-check vetoes on the base rule's fires: %s" % vc.most_common())
    # (2) the logged /base decisions
    eo_rows = by["early_orig"]
    items2, nb = [], 0
    for r in eo_rows:
        if "fire" not in r:
            continue
        hs = [h for h in H if norm(h["url"]) == norm(r.get("url")) and h["t0"] - 1 <= r["t"] <= h["t1"]]
        if not hs:
            continue
        h = hs[0]
        nb += 1
        sref = (r.get("signals") or {}).get("ref")
        ref = {"why": "pending"} if sref in ("pending", "late") else (h["orig"].get("ref") or {})
        t = _title_of(h, by)
        d = EO.with_speedcheck({"fire": bool(r["fire"]), "vetoes": list(r.get("vetoes") or []),
                                "signals": {}}, ref, _proxy_rows(h, by, t), t)
        h["sc_base"] = d
        items2.append((h, bool(r["fire"]), d["fire"]))
    tally("(2) early_orig rows, %d" % nb, items2)
    for h, fb, fs in items2:
        if fb:
            c = [x for x in chk if norm(x.get("url")) == norm(h["url"]) and abs(x["t"] - h["t1"]) < 3]
            print("    fired live: %s  hunt %-6s check %-5s why %-46s | speed check %s %s" % (
                h["url"][-14:], h["oc"], (c[-1].get("agree") if c else None),
                ((c[-1].get("why") if c else "") or "")[:46],
                "FIRES" if fs else "blocks", h["sc_base"]["signals"]["speedcheck"]["vetoes"]))
    if show:
        for h, fb, fs in items:
            if fs:
                print("    (1) fires: %s %-6s %s" % (h["url"][-14:], h["oc"], h["sc"]["signals"]["speedcheck"]))


def main(argv):
    votes_path, paths, show, spd = None, [], False, False
    it = iter(argv)
    for a in it:
        if a == "--votes":
            votes_path = next(it)
        elif a == "--rows":
            show = True
        elif a == "--speedcheck":
            spd = True
        elif a == "--fp":
            EO.REF_FP_MIN = float(next(it))
        elif a == "--core":
            EO.REF_CORE_MIN = float(next(it))
        else:
            paths.append(a)
    rows_all = load(paths)
    H = [h for h in hunts(rows_all) if h["orig"]]
    for h in H:
        h["oc"] = outcome(h)
        h["eo"] = EO.judge_logged(h["orig"])
    T = collections.Counter(h["oc"] for h in H)
    fired = [h for h in H if h["eo"]["fire"]]
    F = collections.Counter(h["oc"] for h in fired)
    plain = T["PLAIN"] + T["NOEDIT"]
    good = F["PLAIN"] + F["NOEDIT"]
    print("hunts %d  outcome %s" % (len(H), dict(T)))
    print("plain-original share: PLAIN %d (%.1f%%), PLAIN+NOEDIT %d (%.1f%%)" % (
        T["PLAIN"], 100.0 * T["PLAIN"] / len(H), plain, 100.0 * plain / len(H)))
    for k in ("PLAIN", "NOEDIT"):
        g = [h for h in H if h["oc"] == k]
        if g:
            nm = [h["p1"]["secs"] for h in g if h["p1"]]
            print("  %s time: song named median %.1f s, full hunt median %.1f s (p90 %.1f)" % (
                k, statistics.median(nm), statistics.median([h["total"] for h in g]),
                pct([h["total"] for h in g], 0.9)))
    print("EARLY ORIGINAL fires on %d hunts (%.1f%%): %s" % (len(fired), 100.0 * len(fired) / len(H),
                                                            dict(F)))
    print("  precision vs hunt (not an edit) %.3f  recall of PLAIN+NOEDIT %.3f  recall of PLAIN %.3f" % (
        good / max(1, len(fired)), good / max(1, plain), F["PLAIN"] / max(1, T["PLAIN"])))
    uniq = {}
    for h in fired:
        uniq[norm(h["url"])] = h
    U = collections.Counter(h["oc"] for h in uniq.values())
    print("  unique links %d: %s" % (len(uniq), dict(U)))
    if fired:
        nm = [h["p1"]["secs"] for h in fired if h["p1"]]
        print("  fired: answer at phase-1 end median %.1f s (p90 %.1f) vs full hunt median %.1f s (p90 %.1f)" % (
            statistics.median(nm), pct(nm, 0.9), statistics.median([h["total"] for h in fired]),
            pct([h["total"] for h in fired], 0.9)))
    for h in fired:
        if h["oc"] == "EDIT":
            cr = (h["ce"] or {}).get("crown") or [""] * 6
            print("  EDIT under the rule: %s | crowned %s" % (
                ((h["named"] or {}).get("title") or "")[:40], (cr[4] or "")[:60]))
    vc = collections.Counter(v for h in H for v in h["eo"]["vetoes"])
    print("  vetoes over all hunts: %s" % vc.most_common(12))
    if votes_path:
        fb = []
        with open(votes_path) as f:
            for line in f:
                try:
                    fb.append(json.loads(line))
                except ValueError:
                    pass
        idx = collections.defaultdict(list)
        for h in H:
            idx[norm(h["url"])].append(h)
        t_min = min(h["t0"] for h in H)
        vr = collections.Counter()
        for v in fb:
            if v.get("kind") != "result" or float(v.get("ts") or 0) < t_min:
                continue
            c = [h for h in idx.get(norm(v.get("url")), []) if h["t1"] <= float(v["ts"]) + 5]
            if not c:
                continue
            h = c[-1]
            vr[(h["eo"]["fire"], v.get("verdict"))] += 1
            if h["eo"]["fire"]:
                print("  vote on a fired hunt: %-5s %s" % (v.get("verdict"), (v.get("crown_title") or "")[:60]))
        print("  votes joined: fired right %d, fired wrong %d, not fired right %d, not fired wrong %d" % (
            vr[(True, "right")], vr[(True, "wrong")], vr[(False, "right")], vr[(False, "wrong")]))
    if show:
        for h in fired:
            print("  %s %-6s %5.1f %5.1f %s %s" % (h["url"][-28:], h["oc"], (h["p1"] or {}).get("secs", 0),
                                                 h["total"], h["eo"]["signals"],
                                                 ((h["named"] or {}).get("title") or "")[:30]))
    if spd:
        speedcheck_report(rows_all, H, show)


if __name__ == "__main__":
    main(sys.argv[1:])
