"""Addify REAL-VOTES BENCHMARK runner (acc-1217, 2026-12-18). Every clip the owners and users voted on
(right / wrong / pick) with its ground truth, driven through a LAB engine the way the app does
(poll /progress, /base, /edits/stream; never /find), and scored:

  right    the crown is one of the clip's truth uploads, or, for a truth that is the song card itself
           ("<song>, no crown", what a right-voted base card showed), no crown and the same song
  wrong    anything else on a clip whose truth is known
  unknown  the truth is not known yet (still run, so timings and crowns are on record)

REPLAY PHONE (default when bench/tables/<id>.json exists): the scan is bound to a phone kit and every
probe the engine asks is answered with the Shazam answer the LIVE scan got for that (offset, rate)
window, so naming is the live naming, no Shazam call leaves the box and two engines see the same
answers. A window the table does not hold answers no_match. --no-replay uses the engine's own Shazam.

  python3 bench/run_bench.py --base http://127.0.0.1:8781 --engine /path/to/engine --out run.jsonl
         [--set bench/real_votes.json] [--only id1,id2] [--no-replay] [--tlog lab/tlog.jsonl]
  python3 bench/run_bench.py --score run.jsonl [--set bench/real_votes.json]

Never point it at a live engine: it refuses ports 8788 and 8795. Audio is never kept (Replay removes
its cuts at once; the engine's own retention rules hold for the scan)."""
import argparse, json, os, shutil, statistics, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--base")
ap.add_argument("--engine", default=os.path.dirname(HERE))
ap.add_argument("--out")
ap.add_argument("--set", default=os.path.join(HERE, "real_votes.json"))
ap.add_argument("--tables", default=os.path.join(HERE, "tables"))
ap.add_argument("--only", default="")
ap.add_argument("--no-replay", action="store_true")
ap.add_argument("--tlog", default=None)
ap.add_argument("--delay", type=float, default=0.9)
ap.add_argument("--gap", type=float, default=6.0)
ap.add_argument("--score", default=None)
ap.add_argument("--dump", default=None)
ap.add_argument("--no-lead", action="store_true")   # score as if CRATE_RESPED_LEAD were off   # dir: the full final payload per clip, minus the wave arrays
A = ap.parse_args()
A.table = None
BASE = [A.base or ""]
LOCK = threading.Lock()
SR, MAXS = 16000, 12.0


def get(path, timeout=420, data=None):
    req = urllib.request.Request(BASE[0] + path, data=data, headers=dict(
        {"User-Agent": "ebro-flow/1"}, **({"Content-Type": "application/json"} if data else {})))
    return urllib.request.urlopen(req, timeout=timeout)


def pcm_of(wav):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", wav, "-t", str(MAXS), "-ac", "1", "-ar", str(SR),
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return out


class Replay(object):
    def __init__(self, url):
        import numpy as np
        self.np = np
        self.table = json.load(open(A.table))
        sys.path.insert(0, A.engine)
        import crate_engine as E
        import find_song as F
        src = E.get_source(url)
        self.tmp = tempfile.mkdtemp()
        try:
            self.specs = {}
            for k in self.table:
                off, rate = (float(x) for x in k.split("|"))
                w = os.path.join(self.tmp, "c.wav")
                F.cut(src["audio"], w, off, rate, span=20)
                self.specs[k] = np.frombuffer(pcm_of(w), dtype=np.int16).astype(np.float64)
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)       # RETENTION: no audio kept
            try:
                E._cleanup_dir(src.get("tmp"))
            except Exception:
                shutil.rmtree(src.get("tmp") or "/nonexistent", ignore_errors=True)
        self.log = []

    def ident(self, pcm):
        np = self.np
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float64)
        best = (None, -1.0, 0)
        n = min(len(x), 3 * SR)
        xs = x[:n] - x[:n].mean()
        for k, y in self.specs.items():
            m = min(len(y), n + 1600)
            if m < n // 2:
                continue
            ys = y[:m] - y[:m].mean()
            L = 1 << int(np.ceil(np.log2(len(xs) + len(ys))))
            cc = np.fft.irfft(np.fft.rfft(ys, L) * np.conj(np.fft.rfft(xs, L)), L)
            lags = np.r_[cc[:1601], cc[-1600:]]
            i = int(np.argmax(np.abs(lags)))
            lag = i if i <= 1600 else i - len(lags)
            seg = y[max(0, lag):max(0, lag) + n]
            if len(seg) < n // 2:
                continue
            xx = xs[:len(seg)]
            seg = seg - seg.mean()
            c = float(np.dot(xx, seg) / (np.linalg.norm(xx) * np.linalg.norm(seg) + 1e-9))
            if c > best[1]:
                best = (k, c, lag)
        return best

    def answer(self, pcm):
        k, c, lag = self.ident(pcm)
        if k is None or c < 0.90:
            ans = {"matched": False, "reason": "no_match", "t_total": 0.5}
            self.log.append({"k": k, "c": round(c, 4), "lag": lag, "ans": "no_match(unknown)"})
        else:
            ans = self.table[k]
            self.log.append({"k": k, "c": round(c, 4), "lag": lag, "ans": ans.get("title") or "no_match"})
        return ans


def phone(kit, rep, stop, st):
    def run():
        while not stop.is_set():
            try:
                r = get("/probes/next?kit=%s&wait=5" % kit, timeout=30)
            except urllib.error.HTTPError as e:
                st["end"] = e.code
                time.sleep(1.0)
                continue
            except Exception:
                time.sleep(0.4)
                continue
            if r.status == 204:
                continue
            pid = r.headers.get("X-Probe-Id")
            pcm = r.read()
            t0 = time.time()
            ans = rep.answer(pcm)
            time.sleep(max(0.0, A.delay - (time.time() - t0)))
            try:
                get("/probes/result?kit=%s" % kit, timeout=30,
                    data=json.dumps({"id": pid, "r": ans}).encode()).read()
            except Exception as e:
                st.setdefault("post_err", []).append(str(e)[:80])
    ts = [threading.Thread(target=run, daemon=True) for _ in range(2)]
    for t in ts:
        t.start()
    return ts


def tlog_scan(url_key, t_from):
    out = {}
    try:
        for line in open(A.tlog):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("t", 0) < t_from:
                continue
            if r.get("stage") == "scan_shazam" and r.get("url") == url_key:
                out.update(sent=r.get("sent"), waited_s=r.get("waited"), http429=r.get("http429"))
    except (OSError, TypeError):
        pass
    return out



def scan(clip):
    url = clip["url"]
    q = urllib.parse.quote(url, safe="")
    tab = os.path.join(A.tables, clip["id"] + ".json")
    A.table = tab if (os.path.exists(tab) and not A.no_replay) else None
    row = {"id": clip["id"], "url": url, "replay": bool(A.table)}
    rep = Replay(url) if A.table else None
    kit = "k" + os.urandom(16).hex()
    stop, st, named = threading.Event(), {}, {}
    t0 = time.time()
    if rep:
        phone(kit, rep, stop, st)

    def poll():
        while not stop.is_set():
            try:
                d = json.loads(get("/progress?url=" + q, 10).read())
                if d.get("named") and "t" not in named:
                    named["t"] = round(time.time() - t0, 1)
            except Exception:
                pass
            stop.wait(1.0)
    threading.Thread(target=poll, daemon=True).start()
    ks = ("&kit=" + kit) if rep else ""
    try:
        d = json.loads(get("/base?url=" + q + "&nocache=1" + ks).read())
    except urllib.error.HTTPError as e:
        d = {"result": "http_%d" % e.code}
    except Exception as e:
        d = {"result": "engine_down", "error": str(e)[:120]}
    row["base_s"] = round(time.time() - t0, 1)
    final = d
    if d.get("result") == "found" and d.get("edits_pending"):
        ev = None
        try:
            for line in get("/edits/stream?url=" + q + ks):
                line = line.rstrip(b"\r\n")
                if line.startswith(b"event:"):
                    ev = line.split(b":", 1)[1].strip().decode()
                elif line.startswith(b"data:") and ev in ("done", "fail"):
                    final = json.loads(line.split(b":", 1)[1].strip() or b"{}")
                    break
        except Exception as e:
            row["stream_end"] = "err:" + str(e)[:100]
    stop.set()
    if A.dump:
        try:
            os.makedirs(A.dump, exist_ok=True)
            fd = {k: v for k, v in final.items() if k not in ("wave", "peaks")}
            json.dump(fd, open(os.path.join(A.dump, clip["id"] + ".json"), "w"))
        except Exception:
            pass
    ex = final.get("exact") or {}
    row.update(total_s=round(time.time() - t0, 1), result=final.get("result"), busy=final.get("busy"),
               base_song=final.get("base_song"), base_artist=final.get("base_artist"),
               crown=ex.get("title"), crown_url=ex.get("url"), core=ex.get("core"),
               speed=final.get("speed"), named_s=named.get("t"),
               closest=(final.get("closest") or {}).get("url"),
               # CRATE_RESPED_LEAD (play-1218): the upload the card leads with when no crown stands
               lead_url=((final.get("closest") or {}).get("url")
                         if (final.get("closest") or {}).get("resped") else None),
               lead_line=((final.get("closest") or {}).get("resped") or {}).get("line"),
               phone_n=(len(rep.log) if rep else None))
    if A.tlog:
        time.sleep(0.5)
        row.update(tlog_scan(url.split("?")[0], t0 - 1))
    return row


def _norm_url(u):
    # a YouTube upload is its video id: dropping the query string folded every watch?v= URL into one,
    # so any YouTube crown scored right on a clip whose truth is a YouTube upload (heard-1218)
    import re
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{6,})", u or "")
    if m:
        return "youtube:" + m.group(1)
    return (u or "").split("?")[0].rstrip("/").lower().replace("://m.", "://").replace("://www.", "://")


def _norm_song(s):
    import re, unicodedata
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = re.sub(r"[\(\[].*?[\)\]]", " ", s)
    return " ".join(re.findall(r"[a-z0-9]+", s))


def verdict(clip, row):
    t = clip.get("truth") or {}
    if not row or row.get("result") is None:
        return "unknown" if not t.get("known") else "wrong"
    if not t.get("known"):
        return "unknown"
    urls = {_norm_url(u) for u in t.get("crown_urls") or []}
    # what the card leads with: a CRATE_RESPED_LEAD upload (play-1218) over the crown or the song card;
    # --no-lead scores the same run as if the flag were off
    shown = (row.get("lead_url") if not A.no_lead else None) or row.get("crown_url")
    if urls and _norm_url(shown) in urls:
        return "right"
    if t.get("song") and not shown:
        a, b = _norm_song(t["song"]), _norm_song(row.get("base_song"))
        if a and b and (a == b or a in b or b in a):
            return "right"
    return "wrong"


def score(rows, clips):
    by = {c["id"]: c for c in clips}
    n = {"right": 0, "wrong": 0, "unknown": 0}
    secs = []
    lines = []
    for r in rows:
        c = by.get(r.get("id"))
        if not c:
            continue
        v = verdict(c, r)
        n[v] += 1
        if r.get("total_s") is not None:
            secs.append(float(r["total_s"]))
        lines.append("%-8s %-18s %-5s | %s | %s" % (v, r["id"], c.get("vote"), (r.get("base_song") or "-")[:30],
                                                   (r.get("crown") or "-")[:50]))
    known = n["right"] + n["wrong"]
    return n, known, (statistics.median(secs) if secs else None), lines


def main():
    clips = json.load(open(A.set))["clips"]
    if A.score:
        rows = [json.loads(l) for l in open(A.score) if l.strip()]
        n, known, med, lines = score(rows, clips)
        print("\n".join(lines))
        print("SCORE right %d / %d known (wrong %d, unknown %d, total %d) | median total %.1f s"
              % (n["right"], known, n["wrong"], n["unknown"], len(rows), med or 0))
        return
    if not A.base or ":8788" in A.base or ":8795" in A.base:
        raise SystemExit("--base must be a LAB engine (refusing 8788 / 8795)")
    only = {x for x in A.only.split(",") if x}
    done = set()
    if A.out and os.path.exists(A.out):
        done = {json.loads(l).get("id") for l in open(A.out) if l.strip()}
    for c in clips:
        if (only and c["id"] not in only) or c["id"] in done:
            continue
        row = scan(c)
        row["verdict"] = verdict(c, row)
        with LOCK:
            open(A.out, "a").write(json.dumps(row) + "\n")
        print("%-8s %-18s total %-6s %-8s %s | crown: %s" % (row["verdict"], c["id"], row["total_s"],
              row["result"], (row["base_song"] or "-")[:30], (row["crown"] or "-")[:50]), flush=True)
        time.sleep(A.gap)


if __name__ == "__main__":
    main()
