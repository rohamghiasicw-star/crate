"""CRATE_SETTLE_SHADOW report (settle-1219). Reads the `settle_probe` / `settle_summary` tlog rows and
prints, per stop rule: how many hunts it would have cut, the median and p90 seconds saved, the share of
hunts where its early answer differs from the final one, and how many of those differences hit a
right-voted answer.

  python3 eval/settle_report.py tlog.jsonl [more.jsonl ...]
         [--feedback feedback.jsonl]              live votes: verdict right + crown_url, joined on the scan url
         [--bench run.jsonl --set bench/real_votes.json]   bench truths, joined on the scan url
         [--all]                                  keep hunts whose fidelity replay missed (default: drop them)
         [--hunts]                                one line per hunt

Rules are recomputed from the probe rows with settle.rules_from_probes, so a new rule needs no redeploy.
A hunt counts only when its summary's fidelity replay reproduced the real crown (fid.crown), because a
probe sequence the machinery cannot close on the real answer says nothing about when it settled.
Seconds saved = the hunt's ranking-pass start (rank_t) minus the probe time the rule stopped at; a rule
that never fires before the end saves 0 and answers the final crown."""
import argparse
import json
import os
import re
import statistics
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import settle as ST     # noqa: E402  (pure helpers only; importing it starts nothing)


def norm_url(u):
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{6,})", u or "")
    if m:
        return "youtube:" + m.group(1)
    return (u or "").split("?")[0].rstrip("/").lower().replace("://m.", "://").replace("://www.", "://")


def norm_song(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = re.sub(r"[\(\[].*?[\)\]]", " ", s)
    return " ".join(re.findall(r"[a-z0-9]+", s))


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round(q * (len(xs) - 1)))))
    return xs[k]


EXTRA = ("stable5_idle", "stable8_idle")


def extra_rules(probes, final_url, rank_t):
    """Report-only variants (not logged by the engine): the crown unchanged for X s with NOTHING
    downloading, wave 1, later waves and lanes alike (pend == 0 and lane == 0)."""
    out = {r: None for r in EXTRA}
    run_start, prev = None, KeyError
    for p in probes:
        cur = p.get("crown")
        if prev is KeyError or cur != prev:
            run_start = p["t"]
        idle = (p.get("w1q") or 0) > 0 and (p.get("pend") or 0) == 0 and (p.get("lane") or 0) == 0
        for x in (5, 8):
            r = "stable%d_idle" % x
            if out[r] is None and idle and p["t"] - run_start >= x:
                out[r] = {"t": p["t"], "saved": round(max(0.0, rank_t - p["t"]), 2) if rank_t else None,
                          "same": cur == final_url, "crown": cur}
        prev = cur
    return out


def load_tlogs(paths):
    probes, summ = {}, {}
    for p in paths:
        with open(p) as f:
            for line in f:
                if '"settle_' not in line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("stage") == "settle_probe":
                    probes.setdefault(r.get("sid"), []).append(r)
                elif r.get("stage") == "settle_summary":
                    summ[r.get("sid")] = r
    return probes, summ


def right_votes(feedback=None, bench=None, vset=None):
    """-> {norm scan url: set of norm crown urls voted / known right} and a set of scan urls whose
    right answer is the song card with no crown."""
    right, nocrown = {}, set()
    if feedback:
        with open(feedback) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("verdict") != "right" or not r.get("url"):
                    continue
                if r.get("kind") not in (None, "result"):
                    continue
                u = norm_url(r["url"])
                if r.get("crown_url"):
                    right.setdefault(u, set()).add(norm_url(r["crown_url"]))
                else:
                    nocrown.add(u)
    if bench and vset:
        clips = {c["id"]: c for c in json.load(open(vset))["clips"]}
        with open(bench) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                c = clips.get(r.get("id"))
                t = (c or {}).get("truth") or {}
                if not t.get("known"):
                    continue
                u = norm_url(r.get("url"))
                for cu in t.get("crown_urls") or []:
                    right.setdefault(u, set()).add(norm_url(cu))
                if t.get("song") and not t.get("crown_urls"):
                    nocrown.add(u)
    return right, nocrown


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tlogs", nargs="+")
    ap.add_argument("--feedback")
    ap.add_argument("--bench")
    ap.add_argument("--set")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--hunts", action="store_true")
    a = ap.parse_args()
    probes, summ = load_tlogs(a.tlogs)
    right, nocrown = right_votes(a.feedback, a.bench, a.set)

    skipped, errors, kept, fid_miss, rank_miss = {}, 0, [], 0, 0
    cpu_probe, eval_cpu, snap_cpu, misses = [], [], [], {}
    for sid, s in summ.items():
        if s.get("error"):
            errors += 1
            continue
        if s.get("skipped"):
            k = str(s["skipped"]).split(" (")[0]
            skipped[k] = skipped.get(k, 0) + 1
            continue
        fid = s.get("fid") or {}
        if not fid.get("rank"):
            rank_miss += 1
        for p in probes.get(sid, []):
            if not p.get("reuse") and p.get("cpu_ms") is not None:
                cpu_probe.append(float(p["cpu_ms"]))
        eval_cpu.append(float(s.get("eval_cpu_ms") or 0))
        snap_cpu.append(float(s.get("snap_cpu_ms") or 0))
        for k, v in (s.get("miss") or {}).items():
            misses[k] = misses.get(k, 0) + v
        if not fid.get("crown"):
            fid_miss += 1
            if not a.all:
                continue
        kept.append(sid)

    print("settle shadow report: %d summaries in %s" % (len(summ), ", ".join(os.path.basename(t) for t in a.tlogs)))
    print("  skipped %s, errors %d; fidelity: crown replay missed %d, ranked-list replay missed %d"
          % (json.dumps(skipped) if skipped else "0", errors, fid_miss, rank_miss))
    print("  hunts counted: %d%s" % (len(kept), " (--all: fidelity misses kept)" if a.all else ""))
    if cpu_probe:
        print("  CPU a decision: median %.1f ms, p90 %.1f ms, max %.1f ms (n=%d); a hunt's decisions: median "
              "%.0f ms, max %.0f ms; in-hunt probe points: median %.2f ms, max %.2f ms a hunt"
              % (pct(cpu_probe, 0.5), pct(cpu_probe, 0.9), max(cpu_probe), len(cpu_probe),
                 pct(eval_cpu, 0.5), max(eval_cpu), pct(snap_cpu, 0.5), max(snap_cpu)))
    if misses:
        print("  memo misses (took the real code's fail-open value): %s" % json.dumps(misses, sort_keys=True))
    if not kept:
        return

    ALL = tuple(ST.RULES) + EXTRA
    lead, per_rule, lines = [], {r: [] for r in ALL}, []
    for sid in kept:
        s = summ[sid]
        ps = sorted(probes.get(sid, []), key=lambda p: (bool(p.get("final")), p.get("t") or 0))
        if not ps:
            continue
        final = s.get("crown")
        rank_t = s.get("rank_t")
        seq = [{"t": p["t"], "crown": p.get("crown"), "fig": p.get("fig"), "w1q": p.get("w1q"),
                "w1p": p.get("w1p"), "pend": p.get("pend"), "lane": p.get("lane")} for p in ps]
        st_t = ST.settle_time(seq, final)
        if st_t is not None and rank_t is not None:
            lead.append(max(0.0, rank_t - st_t))
        rules = ST.rules_from_probes(seq, final, rank_t)
        rules.update(extra_rules(seq, final, rank_t))
        u = norm_url(s.get("url"))
        final_right = bool((final and norm_url(final) in right.get(u, set()))
                           or (final is None and u in nocrown))
        for r in ALL:
            x = rules.get(r)
            saved = (x or {}).get("saved") or 0.0
            same = True if x is None else bool(x.get("same"))
            per_rule[r].append((saved, same, final_right, x is not None and saved > 0))
        if a.hunts:
            lines.append("%-60s final=%-40s settle=%s rank=%s %s" % (
                (s.get("url") or "")[:60], ((s.get("title") or "-")[:40]), st_t, rank_t,
                " ".join("%s:%s%s" % (r, (rules[r] or {}).get("t"), "" if (rules[r] or {}).get("same", True) else "!")
                         for r in ALL)))
    if lines:
        print("\n".join(lines))
    print("\n  oracle (the first moment the would-be crown was the final one and stayed it): settled "
          "%d of %d hunts before the ranking pass; seconds before the hunt ended: median %.1f, p90 %.1f"
          % (sum(1 for x in lead if x > 0), len(kept), pct(lead, 0.5) or 0, pct(lead, 0.9) or 0))
    nv = sum(1 for sid in kept if norm_url(summ[sid].get("url")) in right
             or norm_url(summ[sid].get("url")) in nocrown)
    print("  hunts with a known right answer: %d" % nv)
    print("\n  %-12s %6s %8s %8s %8s %8s %10s %12s" % ("rule", "cuts", "med_s", "p90_s", "med_cut", "p90_cut",
                                                    "changed", "changed_right"))
    for r in ALL:
        xs = per_rule[r]
        if not xs:
            continue
        saved = [x[0] for x in xs]
        cut = [x[0] for x in xs if x[3]]
        changed = [x for x in xs if not x[1]]
        print("  %-12s %3d/%-3d %7.1f %8.1f %8s %8s %4d (%3.0f%%) %6d of %d" % (
            r, len(cut), len(xs), pct(saved, 0.5) or 0, pct(saved, 0.9) or 0,
            "%.1f" % pct(cut, 0.5) if cut else "-", "%.1f" % pct(cut, 0.9) if cut else "-",
            len(changed), 100.0 * len(changed) / len(xs), sum(1 for x in changed if x[2]),
            sum(1 for x in xs if x[2])))
    print("\n  med_s / p90_s: seconds saved over every counted hunt (0 where the rule never cut); med_cut / "
          "p90_cut: over the hunts it cut; changed: its answer differs from the final crown; changed_right: "
          "...and the final crown was the right-voted / known-right answer (of the hunts with one). "
          "*_idle rules are report-only: nothing downloading at all.")


if __name__ == "__main__":
    main()
