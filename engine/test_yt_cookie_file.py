"""Offline checks for the YouTube cookie file route (crate_engine YT_CKF_*, 2026-09-30).

No network and no yt-dlp process: the direct fetch, the android subprocess and Popen are stubbed.
The cookie file is a fixture this test writes with made-up values (FAKEVALUE-...), and the test
proves none of them reaches /health's block or the tlog. Everything lives in a temp dir that is
removed at the end.

Section 13 runs three accounts (CRATE_YT_COOKIES_FILES): rotation, per-account caps, pause, expiry.

Run:  /usr/bin/python3 engine/test_yt_cookie_file.py      (exit 0 = all PASS)
"""
import json, os, shutil, stat, subprocess, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCR = tempfile.mkdtemp(prefix="ytckf_test_")
TLOG = os.path.join(SCR, "tlog.jsonl")
os.environ["CRATE_TIMING"] = TLOG
os.environ.setdefault("CRATE_PHONE_PROBES", "0")
for k in ("CRATE_YT_COOKIES_FILE", "CRATE_YT_COOKIES_FILES", "CRATE_YT_CK_PER_SCAN", "CRATE_YT_CK_PER_HOUR",
          "CRATE_YT_COOKIES_CLIENTS", "PORT"):
    os.environ.pop(k, None)
import crate_engine as E                                   # noqa: E402

FAILS = []
YT = ["https://www.youtube.com/watch?v=%s" % i for i in
      ("t8t13tii-Sw", "h0JrKnBE3nI", "u13V0EgzDVU", "gecMirAbiCI")]
SC = "https://soundcloud.com/someone/some-track"
CK = os.path.join(SCR, "yt-cookies.txt")
REAL_MAIN = sys.modules["__main__"]
REAL_POPEN, REAL_RUN_YTDLP, REAL_DIRECT, REAL_KILLPG = (subprocess.Popen, E._run_ytdlp,
                                                        E._dl_direct, E._killpg)


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def write_cookies(exp_login, exp_sid, signed_in=True, extra=""):
    rows = ["# Netscape HTTP Cookie File", ""]
    if signed_in:
        rows.append(".youtube.com\tTRUE\t/\tTRUE\t%d\tLOGIN_INFO\tFAKEVALUE-login-7f3a" % exp_login)
        rows.append(".youtube.com\tTRUE\t/\tTRUE\t%d\tSAPISID\tFAKEVALUE-sapisid-19c2" % exp_sid)
        rows.append("#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t%d\t__Secure-3PSID\tFAKEVALUE-3psid" % exp_sid)
    rows.append(".youtube.com\tTRUE\t/\tFALSE\t%d\tPREF\tFAKEVALUE-pref" % (time.time() + 9e6))
    rows.append(".google.com\tTRUE\t/\tTRUE\t%d\tSID\tFAKEVALUE-google-sid" % (time.time() + 9e6))
    rows.append("accounts.google.com\tFALSE\t/\tTRUE\t%d\tLSID\tFAKEVALUE-lsid" % (time.time() + 9e6))
    rows.append(".notyoutube.com\tTRUE\t/\tTRUE\t%d\tLOGIN_INFO\tFAKEVALUE-spoof" % (time.time() + 9e6))
    with open(CK, "w") as f:
        f.write("\n".join(rows) + "\n" + extra)
    os.chmod(CK, 0o640)
    t = time.time() + len(FAILS) + 0.01 * _bump()        # a new mtime each write
    os.utime(CK, (t, t))


_B = [0]


def _bump():
    _B[0] += 1
    return _B[0]


def as_live(on, port=8788):
    sys.modules["__main__"] = (types.SimpleNamespace(__file__="/opt/addify/app/engine/server.py",
                                                     PORT=port) if on else REAL_MAIN)


def reset_state():
    E._YTCKF.update({"hour": [], "counts": {}, "streak": 0, "streak_sig": None, "verdict": None,
                     "verdict_sig": None, "last_ok": None, "last_try": None, "last_kind": None,
                     "info": None, "info_sig": None})


class FakePopen(object):
    """A yt-dlp process. mode: ok | refused | rotated | age | timeout | fail."""
    mode = "ok"
    calls = []

    def __init__(self, args, **kw):
        self.args, self.kw, self.returncode, self.pid = list(args), kw, None, 424242
        ck = args[args.index("--cookies") + 1] if "--cookies" in args else None
        seen = {}
        if ck:
            st = os.stat(ck)
            body = open(ck).read()
            seen = {"path": ck, "mode": stat.S_IMODE(st.st_mode),
                    "yt_rows": sum(1 for ln in body.splitlines() if "youtube.com\t" in ln),
                    "google": "google.com" in body, "header": body.startswith("# Netscape"),
                    "login": "LOGIN_INFO" in body}
        FakePopen.calls.append({"args": self.args, "ck": seen, "kw": kw})
        self._t = 0

    def communicate(self, timeout=None):
        m = FakePopen.mode
        if m == "timeout" and self._t == 0:
            self._t = 1
            raise subprocess.TimeoutExpired(self.args, timeout)
        if m == "ok":
            dst = self.args[self.args.index("-o") + 1].replace(".%(ext)s", ".wav")
            with open(dst, "wb") as f:
                f.write(b"RIFF-fake")
            self.returncode = 0
            return None, b""
        self.returncode = -9 if m == "timeout" else 1
        err = {"refused": "ERROR: [youtube] t8t13tii-Sw: Sign in to confirm you're not a bot. Use "
                          "--cookies-from-browser or --cookies for the authentication. See  "
                          "https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp",
               "rotated": "WARNING: [youtube] The provided YouTube account cookies are no longer "
                          "valid. They have likely been rotated in the browser as a security measure.",
               "age": "ERROR: [youtube] abc: Sign in to confirm your age. This video may be "
                      "inappropriate for some users.",
               "fail": "ERROR: unable to download video data: HTTP Error 403: Forbidden",
               "timeout": ""}[m]
        return None, err.encode()


class FakeAbort(object):
    def __init__(self, dead=False):
        self.dead, self.lock, self.procs, self.seen = dead, threading.Lock(), set(), []

    def run(self, args, timeout):
        return False                              # today's route: walled


KILLS = []


def stubs():
    def walled(*a, **k):
        raise RuntimeError("stub: direct path walled")

    def walled_sub(args, **kw):
        raise subprocess.CalledProcessError(1, args)
    E._dl_direct = walled
    E._run_ytdlp = walled_sub
    E.subprocess.Popen = FakePopen
    E._killpg = lambda p: KILLS.append(p)


def unstub():
    E._dl_direct, E._run_ytdlp, E.subprocess.Popen, E._killpg = (REAL_DIRECT, REAL_RUN_YTDLP,
                                                                 REAL_POPEN, REAL_KILLPG)


def mkscan(urls):
    sc = E._YtCkfScan()
    sc.reserve([{"url": u, "source": "youtube" if "youtube" in u else "soundcloud"} for u in urls])
    return sc


def dl(u, i, scan, abort=None):
    return E.dl_clip(u, os.path.join(SCR, "c%d.wav" % i), abort=abort, ytck=scan)


try:
    now = time.time()
    # ---- 1. off: no CRATE_YT_COOKIES_FILE (the Mac) --------------------------------------------
    check("off: path empty by default", E.YT_CKF_PATH == "")
    check("off: state off", E._ytckf_state()[0] == "off")
    as_live(True)
    check("off: no budget even when live", E._ytckf_arm() is None)
    stubs()
    FakePopen.calls = []
    check("off: dl_clip with no ytck makes no cookie call",
          E.dl_clip(YT[0], os.path.join(SCR, "o.wav")) is None and FakePopen.calls == [])
    check("off: caps are 2 / 60", (E.YT_CKF_PER_SCAN, E.YT_CKF_PER_HOUR) == (2, 60))

    # ---- 2. configured, file missing: idle --------------------------------------------------------
    E.YT_CKF_PATH = CK
    check("idle: no file -> idle", E._ytckf_state()[0] == "idle")
    check("idle: no budget", E._ytckf_arm() is None)
    h = E.yt_cookie_health()
    check("idle: health block", h.get("state") == "idle" and h.get("cap_scan") == 2
          and h.get("cap_hour") == 60, h)

    # ---- 3. file states ------------------------------------------------------------------------
    write_cookies(0, 0, signed_in=False)
    check("not signed in (no LOGIN_INFO / SAPISID)", E._ytckf_state()[0] == "not_signed_in")
    check("not signed in: no budget", E._ytckf_arm() is None)
    write_cookies(now - 3 * 86400, now + 9e6)
    check("LOGIN_INFO expired -> expired", E._ytckf_state()[0] == "expired")
    h = E.yt_cookie_health()
    check("expired: health says so, with a date and negative days",
          h["state"] == "expired" and h.get("days_left", 0) < 0 and len(h.get("auth_expires", "")) == 10, h)
    write_cookies(now + 90 * 86400, now + 400 * 86400)
    st, sig, info = E._ytckf_state()
    check("fresh file -> ready", st == "ready", st)
    check("expiry = LOGIN_INFO's (the earlier)", abs(info["expires"] - (now + 90 * 86400)) < 5, info)
    check("#HttpOnly_ rows and youtube rows counted, google rows not", info["rows"] == 4, info)
    wk = lambda u: int((u + 11644473600) * 1e6)                    # Chrome's clock (us since 1601)
    write_cookies(wk(now + 60 * 86400), wk(now + 400 * 86400))
    st, sig, info = E._ytckf_state()
    check("Chrome-clock expiry read as a real date", st == "ready" and abs(info["expires"] - (now + 60 * 86400)) < 5
          and 59 < E.yt_cookie_health().get("days_left", 0) < 61, (st, info))
    write_cookies(wk(now - 86400), wk(now + 400 * 86400))
    check("Chrome-clock expiry in the past -> expired", E._ytckf_state()[0] == "expired")
    write_cookies(int((now + 30 * 86400) * 1000), int((now + 400 * 86400) * 1000))
    check("millisecond expiry read as a real date", abs(E._ytckf_state()[2]["expires"] - (now + 30 * 86400)) < 5)
    write_cookies(0, 0)                                             # session cookies
    check("session cookies (expiry 0) -> ready, no expiry", E._ytckf_state()[0] == "ready"
          and E._ytckf_state()[2]["expires"] is None)
    os.chmod(CK, 0o000)
    if os.geteuid() != 0:
        E._YTCKF["info_sig"] = None
        check("unreadable file -> unreadable", E._ytckf_state()[0] == "unreadable")
    os.chmod(CK, 0o640)
    write_cookies(now + 90 * 86400, now + 400 * 86400)

    # ---- 4. live only -----------------------------------------------------------------------------
    as_live(False)
    check("not server.py: no budget", E._ytckf_arm() is None)
    as_live(True, port=9220)
    check("lab port 9220: no budget", E._ytckf_arm() is None)
    check("lab port: take refuses", E._ytckf_take(mkscan(YT), YT[0]) is None)
    as_live(True)
    check("live 8788 + usable file: a budget", isinstance(E._ytckf_arm(), E._YtCkfScan))

    # ---- 5. reservation ---------------------------------------------------------------------------
    rs = mkscan([SC, YT[2], YT[3], YT[0]])
    check("reserve: SoundCloud skipped, first 2 YouTube rows", rs.picked == [YT[2], YT[3]], rs.picked)
    rs.reserve([{"url": YT[1], "source": "youtube"}])
    check("reserve: a later batch cannot add a third", rs.picked == [YT[2], YT[3]])

    # ---- 6. the fallback --------------------------------------------------------------------------
    reset_state()
    FakePopen.mode, FakePopen.calls = "ok", []
    scan = mkscan(YT)
    got = dl(YT[0], 1, scan)
    c = FakePopen.calls[0] if FakePopen.calls else {}
    check("reserved row: today's route fails, one cookie download lands", bool(got) and len(FakePopen.calls) == 1)
    check("cookie call reads a private copy, not the file itself",
          c.get("ck", {}).get("path") not in (None, CK), c.get("ck"))
    check("the copy keeps every youtube.com row (#HttpOnly_ too) and the header",
          c.get("ck", {}).get("yt_rows") == 4 and c["ck"]["header"] and c["ck"]["login"], c.get("ck"))
    check("the copy drops the google.com session rows", c.get("ck", {}).get("google") is False, c.get("ck"))
    check("the copy is 0600", c.get("ck", {}).get("mode") == 0o600, c.get("ck"))
    check("the copy is gone afterwards", not os.path.exists(c.get("ck", {}).get("path", "/x")))
    check("no --no-warnings on the cookie call (warnings carry the verdict)",
          "--no-warnings" not in c.get("args", []))
    check("no android client on the cookie call", not any("android" in a for a in c.get("args", [])))
    check("sectioned 0-20 s wav, like dl_clip", "*0-20" in c.get("args", []) and "wav" in c.get("args", []))
    check("own process group", c.get("kw", {}).get("start_new_session") is True)
    check("file mode untouched (0640)", stat.S_IMODE(os.stat(CK).st_mode) == 0o640)
    check("state ok after a landed download", E._ytckf_state()[0] == "ok")
    check("the wav is marked as a cookie wav (wall note skips it)", got in scan.paths)
    got2 = dl(YT[0], 2, scan)
    check("same url again in the scan: no second cookie call", got2 is None and len(FakePopen.calls) == 1)
    got3 = dl(YT[2], 3, scan)
    check("unreserved row gets no cookie call", got3 is None and len(FakePopen.calls) == 1)
    got4 = dl(YT[1], 4, scan)
    check("second reserved row: second cookie call", bool(got4) and len(FakePopen.calls) == 2)
    check("per-scan cap 2 reached", scan.n == 2)
    sc2 = mkscan([SC])
    check("SoundCloud never takes the route", dl(SC, 5, sc2) is None and len(FakePopen.calls) == 2)

    # ---- 7. hour cap ------------------------------------------------------------------------------
    E._YTCKF["hour"][:] = [time.time() - 10] * 60
    check("60 in the last hour: refused", dl(YT[0], 6, mkscan(YT)) is None and len(FakePopen.calls) == 2)
    E._YTCKF["hour"][:] = [time.time() - 3700] * 60
    check("an hour later: allowed again", bool(dl(YT[0], 7, mkscan(YT))) and len(FakePopen.calls) == 3)

    # ---- 8. verdicts ------------------------------------------------------------------------------
    reset_state()
    FakePopen.calls = []
    FakePopen.mode = "age"
    dl(YT[0], 8, mkscan(YT))
    check("'confirm your age' is a failed row, not a refusal",
          E._YTCKF["last_kind"] == "failed" and E._ytckf_state()[0] == "ready")
    FakePopen.mode = "fail"
    dl(YT[0], 9, mkscan(YT))
    check("HTTP 403 on the media is failed, not refused", E._YTCKF["last_kind"] == "failed")
    FakePopen.mode = "timeout"
    KILLS[:] = []
    dl(YT[0], 10, mkscan(YT))
    check("timeout: kind timeout, process group killed", E._YTCKF["last_kind"] == "timeout" and len(KILLS) == 1)
    FakePopen.mode = "rotated"
    dl(YT[0], 11, mkscan(YT))
    check("rotated-cookies warning -> refused", E._ytckf_state()[0] == "refused")
    FakePopen.mode = "refused"
    dl(YT[0], 12, mkscan(YT))
    check("2 refusals: still tries (refused)", E._ytckf_state()[0] == "refused")
    dl(YT[0], 13, mkscan(YT))
    check("3 refusals in a row: paused", E._ytckf_state()[0] == "paused")
    check("paused: no budget for the next scan", E._ytckf_arm() is None)
    n = len(FakePopen.calls)
    check("paused: take refuses", dl(YT[0], 14, mkscan(YT)) is None and len(FakePopen.calls) == n)
    E._YTCKF["last_try"] = time.time() - E.YT_CKF_PAUSE_S - 1
    check("pause over after YT_CKF_PAUSE_S: usable again", E._ytckf_state()[0] == "refused")
    E._YTCKF["last_try"] = time.time()
    write_cookies(now + 90 * 86400, now + 400 * 86400)
    check("a new file ends the pause: ready", E._ytckf_state()[0] == "ready")

    # ---- 9. hunt budget --------------------------------------------------------------------------
    reset_state()
    FakePopen.mode, FakePopen.calls = "ok", []
    ab = FakeAbort()
    got = dl(YT[0], 15, mkscan(YT), abort=ab)
    check("with a live budget: cookie download lands, proc registered then released",
          bool(got) and ab.procs == set() and len(FakePopen.calls) == 1)
    check("dead budget: no cookie call", dl(YT[0], 16, mkscan(YT), abort=FakeAbort(dead=True)) is None
          and len(FakePopen.calls) == 1)

    # ---- 10. env can lower the caps, never raise them ------------------------------------------------
    os.environ["CRATE_YT_CK_PER_SCAN"], os.environ["CRATE_YT_CK_PER_HOUR"] = "5", "500"
    check("env cannot raise: 2 / 60", (E._ytckf_int("CRATE_YT_CK_PER_SCAN", 2, 2),
                                       E._ytckf_int("CRATE_YT_CK_PER_HOUR", 60, 60)) == (2, 60))
    os.environ["CRATE_YT_CK_PER_SCAN"], os.environ["CRATE_YT_CK_PER_HOUR"] = "1", "junk"
    check("env can lower; junk keeps the default", (E._ytckf_int("CRATE_YT_CK_PER_SCAN", 2, 2),
                                                    E._ytckf_int("CRATE_YT_CK_PER_HOUR", 60, 60)) == (1, 60))
    os.environ.pop("CRATE_YT_CK_PER_SCAN"), os.environ.pop("CRATE_YT_CK_PER_HOUR")

    # ---- 12. route dead (2026-10-06): a reserved row skips today's certain failure ------------------
    route_calls = []

    def counting_walled(*a, **k):
        route_calls.append(1)
        raise RuntimeError("stub: direct path walled")
    E._dl_direct = counting_walled
    FakePopen.mode = "ok"
    E._YTCKF["hour"][:] = []
    E._YTCKF["streak"] = 0
    E._YT_ROUTE["fails"] = 0
    s12 = mkscan(YT)
    n0 = len(FakePopen.calls)
    got12 = dl(YT[0], 40, s12)
    check("route alive: a reserved row tries today's route first", bool(got12) and len(route_calls) == 1
          and len(FakePopen.calls) == n0 + 1, (len(route_calls), len(FakePopen.calls) - n0))
    check("today's failures counted", E._YT_ROUTE["fails"] >= 1, E._YT_ROUTE)
    E._YT_ROUTE["fails"] = E.YT_ROUTE_DEAD_AFTER
    route_calls[:] = []
    got13 = dl(YT[1], 41, s12)
    check("route dead: a reserved row goes straight to the cookie download",
          bool(got13) and route_calls == [] and len(FakePopen.calls) == n0 + 2, (route_calls, len(FakePopen.calls) - n0))
    # YT DEAD SKIP off: the pre-2026-12-09 behaviour, line for line
    E.YT_DEAD_SKIP = False
    got14 = dl(YT[2], 42, s12)
    check("route dead (skip off): an unreserved row still runs today's route, no cookie call",
          got14 is None and len(route_calls) == 1 and len(FakePopen.calls) == n0 + 2)
    FakePopen.mode = "fail"
    s15 = mkscan(YT)
    route_calls[:] = []
    got15 = dl(YT[0], 43, s15)
    check("route dead + cookie miss (skip off): today's route still runs after it",
          got15 is None and len(route_calls) == 1)
    # YT DEAD SKIP on (the default): no today's route while it is dead, except one canary a window
    E.YT_DEAD_SKIP = True
    FakePopen.mode = "ok"

    def counting_bot_wall(*a, **k):
        route_calls.append(1)
        raise RuntimeError("ERROR: [youtube] x: Sign in to confirm you're not a bot.")
    E._dl_direct = counting_bot_wall
    E._YT_ROUTE["fails"] = E.YT_ROUTE_DEAD_AFTER
    E._YT_ROUTE["wall"] = 0                    # dead, but not on the bot wall: no skip
    E._YT_CANARY["t"] = time.time()
    route_calls[:] = []
    check("dead skip: a dead route that is not the bot wall is never skipped",
          not E._yt_dead_skip("https://www.youtube.com/watch?v=zzzzzzzzzzz"))
    E._YT_ROUTE["wall"] = E.YT_ROUTE_DEAD_AFTER
    E._YT_CANARY["t"] = time.time()            # canary not due
    s16 = mkscan(YT)
    route_calls[:] = []
    n1 = len(FakePopen.calls)
    got16 = dl(YT[0], 44, s16)                 # reserved: the cookie download, as before
    got17 = dl(YT[2], 45, s16)                 # unreserved: fails at once, no route, no cookie
    check("dead skip: reserved row still takes its cookie download", bool(got16) and route_calls == []
          and len(FakePopen.calls) == n1 + 1, (route_calls, len(FakePopen.calls) - n1))
    check("dead skip: unreserved row fails at once, no route call, no cookie call",
          got17 is None and route_calls == [] and len(FakePopen.calls) == n1 + 1)
    FakePopen.mode = "fail"
    s18 = mkscan(YT)
    got18 = dl(YT[0], 46, s18)
    check("dead skip + cookie miss: no route call after it", got18 is None and route_calls == [])
    E._YT_CANARY["t"] = 0.0                    # canary due: the next row runs today's route once
    got19 = dl(YT[2], 47, s18)
    got20 = dl(YT[1], 48, mkscan([]))
    check("dead skip: one canary per window runs today's route", got19 is None and got20 is None
          and len(route_calls) == 1, route_calls)
    FakePopen.mode = "ok"
    E._yt_route_note(True)
    check("one success on today's route lifts it", not E._yt_route_dead())
    check("canary window defaults to 900 s", E.YT_DEAD_CANARY_S == 900.0, E.YT_DEAD_CANARY_S)
    os.environ["CRATE_YT_DEAD_CANARY_S"] = "300"
    check("CRATE_YT_DEAD_CANARY_S is read", E._ytckf_int("CRATE_YT_DEAD_CANARY_S", 900, 86400) == 300)
    os.environ.pop("CRATE_YT_DEAD_CANARY_S")
    os.environ["CRATE_YT_CK_PER_SCAN"], os.environ["CRATE_YT_CK_PER_HOUR"] = "9", "999"
    check("env can raise the caps to 6 / 150, no higher",
          (E._ytckf_int("CRATE_YT_CK_PER_SCAN", 2, 6), E._ytckf_int("CRATE_YT_CK_PER_HOUR", 60, 150)) == (6, 150))
    os.environ.pop("CRATE_YT_CK_PER_SCAN"), os.environ.pop("CRATE_YT_CK_PER_HOUR")
    stubs()

    # ---- 13. several accounts (CRATE_YT_COOKIES_FILES, 2026-12-11) ---------------------------------
    CKB = os.path.join(SCR, "yt-cookies-roham2003.txt")
    CKC = os.path.join(SCR, "yt-cookies-rg-rohamresults.txt")
    os.environ["CRATE_YT_COOKIES_FILE"], os.environ["CRATE_YT_COOKIES_FILES"] = CK, " %s, %s ,,%s,%s" % (CKB, CK, CKC, CKB)
    check("env: FILE + FILES union, de-duplicated, FILE first", E._ytckf_parse_paths() == [CK, CKB, CKC],
          E._ytckf_parse_paths())
    os.environ.pop("CRATE_YT_COOKIES_FILE")
    check("env: FILES alone works, its first is the first account", E._ytckf_parse_paths()[0] == CKB)
    os.environ.pop("CRATE_YT_COOKIES_FILES")
    check("env: neither set -> no accounts", E._ytckf_parse_paths() == [])

    def clone(dst, exp_login=None):
        if exp_login is not None:
            write_cookies(exp_login, now + 400 * 86400)
            shutil.copyfile(CK, dst)
            write_cookies(now + 90 * 86400, now + 400 * 86400)
        else:
            shutil.copyfile(CK, dst)
        os.chmod(dst, 0o640)
        t = time.time() + 0.01 * _bump()
        os.utime(dst, (t, t))

    def reset_multi():
        reset_state()
        E._YTCKF_ACCTS.clear()
        E._YTCKF_RR[0] = 0

    def ck_rows(n):
        rows = [json.loads(ln) for ln in open(TLOG) if '"yt_ck"' in ln]
        return [r for r in rows if r.get("stage") == "yt_ck"][-n:]

    YTN = ["https://www.youtube.com/watch?v=mult%07d" % i for i in range(22)]
    write_cookies(now + 90 * 86400, now + 400 * 86400)
    clone(CKB)
    clone(CKC)
    saved_paths, saved_scan = (E.YT_CKF_PATH, list(E.YT_CKF_PATHS)), E.YT_CKF_PER_SCAN
    E.YT_CKF_PATH, E.YT_CKF_PATHS, E.YT_CKF_PER_SCAN = CK, [CK, CKB, CKC], 6
    stubs()
    reset_multi()
    FakePopen.mode, FakePopen.calls = "ok", []
    # SCAN TOTAL (2026-12-13): by default 3 accounts share one scan's 6, they no longer multiply it
    check("default scan total is 6", E.YT_CKF_SCAN_TOTAL == 6, E.YT_CKF_SCAN_TOTAL)
    s = E._ytckf_arm()
    check("3 accounts, default total: cap 6 (was 6 x 3 = 18)", s is not None and s.cap == 6, s and s.cap)
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    got = [dl(u, 90 + i, s) for i, u in enumerate(YTN[:8])]
    per = {os.path.basename(p): n for p, n in s.per.items()}
    check("3 accounts, default total: 6 downloads, 2 per account, rows 7-8 none",
          sum(1 for g in got if g) == 6 and sorted(per.values()) == [2, 2, 2], per)
    check("health cap_scan_now follows the total", E.yt_cookie_health()["cap_scan_now"] == 6,
          E.yt_cookie_health().get("cap_scan_now"))
    E.YT_CKF_SCAN_TOTAL = 12
    s = E._ytckf_arm()
    check("CRATE_YT_CK_SCAN_TOTAL=12: cap 12", s is not None and s.cap == 12, s and s.cap)
    E.YT_CKF_PER_SCAN = 2
    s = E._ytckf_arm()
    check("total 12, per-scan 2 x 3 accounts: cap 6 (the lower)", s is not None and s.cap == 6, s and s.cap)
    E.YT_CKF_PER_SCAN = 6
    os.environ["CRATE_YT_CK_SCAN_TOTAL"] = "40"
    check("env cannot raise the total past 12", E._ytckf_int("CRATE_YT_CK_SCAN_TOTAL", 6, 12) == 12)
    os.environ.pop("CRATE_YT_CK_SCAN_TOTAL")
    # the multi-account checks below were written for the multiplied cap: run them with room for it
    saved_total = E.YT_CKF_SCAN_TOTAL
    E.YT_CKF_SCAN_TOTAL = 18
    reset_multi()
    FakePopen.mode, FakePopen.calls = "ok", []
    sigs0 = [E._ytckf_sig(p) for p in (CK, CKB, CKC)]
    s = E._ytckf_arm()
    check("3 accounts: per-scan cap = 6 x 3 live = 18", s is not None and s.cap == 18, s and s.cap)
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    check("3 accounts: 18 rows reserved of 22", len(s.picked) == 18, len(s.picked))
    got = [dl(u, 100 + i, s) for i, u in enumerate(YTN[:6])]
    rr = [r.get("acct") for r in ck_rows(6)]
    check("rotation: 6 rows go A, B, C, A, B, C",
          rr == [os.path.basename(p) for p in (CK, CKB, CKC) * 2] and all(got), rr)
    got = [dl(u, 110 + i, s) for i, u in enumerate(YTN[6:22])]
    per = {os.path.basename(p): n for p, n in s.per.items()}
    check("per-scan cap per account: 6 each, 18 in all, rows 19-22 get none",
          sum(1 for g in got if g) == 12 and s.n == 18 and sorted(per.values()) == [6, 6, 6]
          and len(FakePopen.calls) == 18, (per, s.n, len(FakePopen.calls)))
    check("each account counts its own hour", [len(E._ytckf_acct(p)["hour"]) for p in (CK, CKB, CKC)] == [6, 6, 6])
    check("each copy came from a file with the same 4 youtube rows, no google rows",
          all(c["ck"].get("yt_rows") == 4 and c["ck"].get("google") is False for c in FakePopen.calls))
    check("no cookie file written (mtime, size and mode untouched)",
          [E._ytckf_sig(p) for p in (CK, CKB, CKC)] == sigs0
          and all(stat.S_IMODE(os.stat(p).st_mode) == 0o640 for p in (CK, CKB, CKC)))

    # one account at its hour cap: skipped, the other two carry the scan
    reset_multi()
    FakePopen.calls = []
    E._YTCKF["hour"][:] = [time.time() - 10] * E.YT_CKF_PER_HOUR
    s = E._ytckf_arm()
    check("hour cap: A full -> cap 6 x 2 = 12", s is not None and s.cap == 12, s and s.cap)
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    got = [dl(u, 130 + i, s) for i, u in enumerate(YTN[:14])]
    per = {os.path.basename(p): n for p, n in s.per.items()}
    check("hour cap: A gets none, B and C 6 each", sum(1 for g in got if g) == 12
          and per == {os.path.basename(CKB): 6, os.path.basename(CKC): 6}
          and len(E._YTCKF["hour"]) == E.YT_CKF_PER_HOUR, per)
    E._ytckf_acct(CKB)["hour"][:] = [time.time() - 10] * (E.YT_CKF_PER_HOUR - 1)
    s = E._ytckf_arm()
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    got = [dl(u, 150 + i, s) for i, u in enumerate(YTN[:4])]
    check("hour cap mid-scan: B's last slot spent, then only C", sum(1 for g in got if g) == 4
          and s.per.get(CKB) == 1 and s.per.get(CKC) == 3 and CK not in s.per, s.per)

    # refusals are counted per account; a paused account is skipped
    reset_multi()
    FakePopen.mode, FakePopen.calls = "refused", []
    s = E._ytckf_arm()
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    [dl(u, 170 + i, s) for i, u in enumerate(YTN[:3])]
    check("3 refusals spread over 3 accounts: none paused (streak is per account)",
          [E._ytckf_state(path=p)[0] for p in (CK, CKB, CKC)] == ["refused"] * 3)
    E._YTCKF_RR[0] = 1
    sB = E._YtCkfScan(cap=6)
    sB.reserve([{"url": u, "source": "youtube"} for u in YTN])
    E._YTCKF_RR[0] = 1
    dl(YTN[0], 190, sB)
    E._YTCKF_RR[0] = 1
    dl(YTN[1], 191, sB)
    check("B refused 3 in a row: B paused, A and C still refused (usable)",
          [E._ytckf_state(path=p)[0] for p in (CK, CKB, CKC)] == ["refused", "paused", "refused"],
          [E._ytckf_state(path=p)[0] for p in (CK, CKB, CKC)])
    FakePopen.mode, FakePopen.calls = "ok", []
    s = E._ytckf_arm()
    check("paused B: cap 6 x 2 = 12", s is not None and s.cap == 12, s and s.cap)
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    got = [dl(u, 200 + i, s) for i, u in enumerate(YTN[:4])]
    rr = [r.get("acct") for r in ck_rows(4)]
    check("paused B skipped: rows go to A and C only", all(got) and os.path.basename(CKB) not in rr
          and set(rr) == {os.path.basename(CK), os.path.basename(CKC)}, rr)
    h = E.yt_cookie_health()
    hs = {a["file"]: a["state"] for a in h.get("accounts", [])}
    check("health: per-account states by basename", hs == {os.path.basename(CK): "ok",
          os.path.basename(CKB): "paused", os.path.basename(CKC): "ok"}, hs)
    check("health: route state = best account, live 2, totals summed",
          h["state"] == "ok" and h["live"] == 2 and h["cap_scan_now"] == 12
          and h["cap_hour_total"] == 3 * E.YT_CKF_PER_HOUR
          and h["counts"].get("refused") == 5 and h["counts"].get("ok") == 4
          and h["used_hour"] == 9, h)
    check("health: legacy keys all present", all(k in h for k in (
        "state", "cap_scan", "cap_hour", "file_age_h", "signed_in", "auth_expires", "days_left",
        "used_hour", "counts", "last_kind", "last_ok_ago_s", "last_try_ago_s")), sorted(h))
    hj = json.dumps(h)
    check("health: no cookie value, no directory, only basenames", "FAKEVALUE" not in hj and SCR not in hj, hj)

    # an expired login is skipped too; all three out -> no budget
    clone(CKC, exp_login=now - 86400)
    check("expired C: state expired", E._ytckf_state(path=CKC)[0] == "expired")
    s = E._ytckf_arm()
    check("expired C + paused B: cap 6 x 1 = 6, all on A", s is not None and s.cap == 6, s and s.cap)
    s.reserve([{"url": u, "source": "youtube"} for u in YTN])
    got = [dl(u, 220 + i, s) for i, u in enumerate(YTN[:7])]
    check("expired C + paused B: A takes 6, row 7 none", sum(1 for g in got if g) == 6
          and s.per == {CK: 6}, s.per)
    E._YTCKF.update({"streak": 3, "streak_sig": E._ytckf_sig(CK), "last_try": time.time()})
    check("A paused too: no account usable -> no budget, health paused",
          E._ytckf_arm() is None and E.yt_cookie_health()["state"] == "paused" and E.yt_cookie_health()["live"] == 0)
    log = open(TLOG).read()
    check("tlog names accounts by basename only", '"acct": "yt-cookies-roham2003.txt"' in log
          and SCR + "/yt-cookies" not in log and "FAKEVALUE" not in log)

    # one file: the multi keys never appear, the scan cap is the single cap
    write_cookies(now + 90 * 86400, now + 400 * 86400)          # a new A file ends its pause
    clone(CKC)
    E.YT_CKF_PATHS = [CK]
    s = E._ytckf_arm()
    h = E.yt_cookie_health()
    check("one file via FILES: cap 6, no accounts/live keys",
          s is not None and s.cap == 6 and "accounts" not in h and "live" not in h, (s and s.cap, sorted(h)))
    E.YT_CKF_PATH, E.YT_CKF_PATHS = saved_paths
    E.YT_CKF_PER_SCAN = saved_scan
    E.YT_CKF_SCAN_TOTAL = saved_total
    write_cookies(now + 90 * 86400, now + 400 * 86400)

    # ---- 11. nothing secret leaves -----------------------------------------------------------------
    h = json.dumps(E.yt_cookie_health())
    log = open(TLOG).read() if os.path.exists(TLOG) else ""
    check("health block carries no cookie value", "FAKEVALUE" not in h, h)
    check("tlog carries no cookie value", "FAKEVALUE" not in log)
    check("tlog yt_ck rows exist with kind/ok/counts", '"stage": "yt_ck"' in log and '"kind": "refused"' in log)
    check("tlog error text has its URL cut", "github.com" not in log and "<url>" in log)
    check("health has counts and times", '"counts"' in h and '"used_hour"' in h and '"last_try_ago_s"' in h, h)
finally:
    unstub()
    sys.modules["__main__"] = REAL_MAIN
    shutil.rmtree(SCR, ignore_errors=True)

print("%d FAIL" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
