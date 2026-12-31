"""CRATE_KNOWN_LIB (acc-1230, Wednesday 30 December 2026), default OFF. EVERY UPLOAD WE PROVED RIGHT ANSWERED ONE REEL AND WAS FORGOTTEN.

A correction is tied to its reel's link. The same sound sits under other reels, and each of them is hunted from nothing. This keeps the
PRINT (chromaprint, never the audio) of every upload proven right, and slides each new clip along all of them. Measured on 416 reels the
Mac holds, against the 79 uploads of the 98 corrections that could be printed: 9 reels that had no correction of their own were answered,
at 0.817 to 0.956 against 0.602 to 0.722 reversed, two of them voted wrong on live; nothing else passed (the best others read 0.70 to
0.74 with the reversed clip as high). 40 ms for 80 prints.

A hit is never an answer. It enters the hunt the way an owners' correction does (its download, verify(), every crown gate, the reversed
control), with a bass limit on top because a print can't hear EQ. A refused one leaves no trace in the answer.

    python3 knownlib.py build corrections.json prints.json known_prints.npz
prints.json: {"<upload url>|<speed>": [chromaprint words]}, speed = how fast the clip plays the upload (1.0 almost always)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

FP_MIN = 0.80            # the print agrees at least this well with the upload
REV_GAP = 0.12           # ...and beats the clip played backwards on the same upload by this
FRAMES_MIN = 60          # about 10 s of clip; a shorter one lines up by luck too easily
OVERLAP = 0.7            # the clip may hang over an end of the upload by 30%
DT = 0.1238              # seconds a chromaprint word
POLL_S = 5.0
_POP = np.array([bin(i).count("1") for i in range(65536)], dtype=np.uint8)


def fp_file(path, secs=24, reverse=False):
    """chromaprint words of a clip's first `secs`, or None. Reversed: the same seconds, backwards."""
    tmp = None
    try:
        if reverse:
            fd, tmp = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-t", str(secs), "-i", path, "-ac", "1", "-ar", "11025",
                            "-af", "areverse", tmp], check=True, timeout=20)
            path = tmp
        out = subprocess.run(["fpcalc", "-raw", "-length", str(secs), path], capture_output=True, text=True, timeout=20).stdout
        m = re.search(r"FINGERPRINT=([\d,]+)", out)
        return np.array([int(v) & 0xffffffff for v in m.group(1).split(",")], dtype=np.uint32) if m else None
    except Exception:
        return None
    finally:
        if tmp:
            try:
                os.remove(tmp)              # RETENTION
            except OSError:
                pass


def slide(c, k):
    """-> (agreement 0..1, offset of the clip's first word in `k`) at the best place."""
    n, m = len(c), len(k)
    over = int(n * (1 - OVERLAP))
    if n < 1 or m < n - over:
        return 0.0, 0
    pad = np.zeros(over, dtype=np.uint32)
    x = np.lib.stride_tricks.sliding_window_view(np.concatenate([pad, k, pad]), n) ^ c
    same = 32 - (_POP[x & 0xffff] + _POP[x >> 16]).astype(np.int16)
    pos = np.arange(x.shape[0])[:, None] + np.arange(n)[None, :]
    on = (pos >= over) & (pos < over + m)               # words that lie on the upload, not on the padding
    cnt = on.sum(1)
    sc = np.where(cnt >= n - over, (same * on).sum(1) / (32.0 * np.maximum(cnt, 1)), 0.0)
    i = int(sc.argmax())
    return float(sc[i]), i - over


class Lib(object):
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.rows, self.sig, self.next = [], None, 0.0

    def poll(self):
        """The file again when it changed. A bad file keeps the last good one."""
        with self.lock:
            now = time.time()
            if now < self.next:
                return self.rows
            self.next = now + POLL_S
            try:
                st = os.stat(self.path)
                sig = (st.st_mtime, st.st_size)
            except OSError:
                self.rows, self.sig = [], None
                return self.rows
            if sig != self.sig:
                try:
                    with np.load(self.path, allow_pickle=False) as z:
                        meta, off, data = json.loads(bytes(z["meta"]).decode("utf-8")), z["off"], z["data"]
                    self.rows = [(m, data[off[i]:off[i + 1]]) for i, m in enumerate(meta)]
                except Exception as e:
                    print("[knownlib] not read: %s" % type(e).__name__, file=sys.stderr, flush=True)
                self.sig = sig
            return self.rows

    def find(self, audio, url=None, log=None):
        """-> an entry shaped like a correction's ("lib": True), or None. Never raises."""
        t0, info = time.time(), {}
        try:
            rows = self.poll()
            c = fp_file(audio) if rows and audio else None
            if c is None or len(c) < FRAMES_MIN:
                info["why"] = "no prints" if not rows else "short"
                return None
            best = max(((slide(c, k), m) for m, k in rows), key=lambda r: r[0][0])
            (fp, off), m = best
            info.update(n=len(rows), fp=round(fp, 4), right=m["right_url"][:120], at=round(off * DT, 1))
            if fp < FP_MIN:
                info["why"] = "under the bar"
                return None
            r = fp_file(audio, reverse=True)
            rev = slide(r, next(k for x, k in rows if x is m))[0] if r is not None else 1.0
            info["rev"] = round(rev, 4)
            if fp - rev < REV_GAP:
                info["why"] = "as close backwards"
                return None
            e = {k: m[k] for k in ("right_url", "right_title", "song", "artist", "right_by") if m.get(k)}
            e.update(url=url, at=max(0.0, round(off * DT, 1)), lib=True, lib_fp=round(fp, 4))
            if abs(float(m.get("speed") or 1.0) - 1.0) > 1e-3:
                e["speed"] = float(m["speed"])
            info["why"] = "hit"
            return e
        except Exception as ex:
            info["why"] = "error:" + type(ex).__name__
            return None
        finally:
            if log is not None:
                try:
                    log("known_lib", time.time() - t0, **info)
                except Exception:
                    pass


def build(corrections, prints, out):
    """One row an upload and speed. An entry whose song is named goes before one without."""
    E, P = json.load(open(corrections)), json.load(open(prints))
    by = {}
    for e in sorted(E, key=lambda e: not e.get("song")):
        by.setdefault(e["right_url"], e)
    meta, data, off = [], [], [0]
    for key, words in sorted(P.items()):
        u, sp = key.rsplit("|", 1)
        e = by.get(u)
        if e is None or len(words) < FRAMES_MIN:
            continue
        meta.append(dict({k: e[k] for k in ("right_title", "song", "artist", "right_by") if e.get(k)}, right_url=u, speed=float(sp)))
        data.append(np.array(words, dtype=np.uint32))
        off.append(off[-1] + len(words))
    tmp = out + ".tmp.npz"
    np.savez_compressed(tmp, meta=np.frombuffer(json.dumps(meta, ensure_ascii=False).encode("utf-8"), dtype=np.uint8),
                        off=np.array(off, dtype=np.int64), data=np.concatenate(data) if data else np.zeros(0, np.uint32))
    os.replace(tmp, out)
    return len(meta)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "build":
        print(build(*sys.argv[2:5]), "prints written")
    else:
        sys.exit(__doc__)
