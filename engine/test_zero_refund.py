"""ZERO ERRORS, the limiter half (Wednesday 16 December 2026). The page asks a failed scan again quietly (crate.html
zeroBase / zeroListen), so a scan that ended in an error is refunded like a busy one: twenty failed asks in a row never
earn the per-user "limit" answer, while found songs are still charged (the 9th new scan in a burst is refused).
Usage: /usr/bin/python3 engine/test_zero_refund.py"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ratelimit as RL

RES = []
def check(cid, what, ok, ev=None):
    RES.append(bool(ok)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  %r" % (ev,)))

class H(object):
    def __init__(self, ip):
        self.client_address = (ip, 40000); self.headers = {}

def burst(ip, answer, n):
    refused = None
    for i in range(n):
        tk, ref = RL.admit_scan(H(ip), "/base", None)
        if ref:
            refused = i + 1; break
        RL.settle(tk, answer)
    return refused

RL.reload({"ADDIFY_RATE_LIMIT": "enforce"})
r = burst("203.0.113.5", {"result": "error", "error": "instagram did not answer (busy or rate limited)"}, 20)
check("ZR1", "20 asks that end in an error are never refused (refunded)", r is None, r)
r = burst("203.0.113.6", {"result": "error", "error": "instagram reel is private"}, 20)
check("ZR2", "an unreadable link's error is refunded too", r is None, r)
r = burst("203.0.113.7", {"result": "found", "base_song": "Song"}, 20)
check("ZR3", "found songs are still charged: the 9th new scan in a burst is refused", r == 9, r)
r = burst("203.0.113.8", None, 20)
check("ZR4", "an ask that sent nothing (None) is charged as before", r == 9, r)
r = burst("203.0.113.9", {"result": "rate_limited", "busy": "shazam"}, 20)
check("ZR5", "a Shazam busy is refunded as before", r is None, r)
RL.reload({})
print("\n%d checks, %d failed" % (len(RES), RES.count(False)))
sys.exit(1 if False in RES else 0)
