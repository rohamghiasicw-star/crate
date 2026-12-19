"""Persistent yt-dlp download worker for crate_engine (CRATE_YTDLP_WORKER, ytworker-1218).

One process imports yt_dlp once and then serves download requests one at a time, instead of a
fresh `yt-dlp` interpreter per download. On the 4 vCPU box a subprocess head download costs about
3.0 CPU-s, a warm worker about 1.3 (cpu-profile-2026-12-18.md): the interpreter start, the imports
and the extractor setup are paid once per worker, not once per download.

SAME COMMAND AS THE CLI. A request carries the argv the engine would have run after the runner
(`python -m yt_dlp` or the venv's `yt-dlp` script). It is parsed by yt_dlp.parse_options, the very
function the CLI's main runs, and downloaded by a FRESH YoutubeDL per request (a reused instance
keeps session cookies between requests; see yt_search_worker.py). Process-wide state a fresh CLI
process would not carry (the PO token memory cache) is cleared before every request, so one
account's request never sees another account's session.

Protocol: JSON lines. The worker writes {"id": "ready", "pid", "ver"} once, then for every request
{"id", "argv"} it writes one {"id", "rc", "err", "cpu", "wall", "rss_kb", "jobs", "bye"} line.
`err` is what the CLI would have written to stderr (last 8 KB), `rc` its exit code, `cpu` the CPU
seconds this request cost (the worker and every child it waited for: ffmpeg, the JS runtime).
`bye` = the worker exits right after this reply (its memory passed the cap or it served its job
quota); the engine starts a fresh one. The protocol runs on a private copy of fd 1: fd 1 itself
points at /dev/null, so nothing yt-dlp prints can corrupt it. Exits when stdin closes.

Runs under the interpreter of the yt-dlp build it stands in for (the venv python on the server;
Homebrew's python for YouTube on the Mac), so it must stay stdlib + yt_dlp only."""
import json
import os
import sys
import tempfile
import time

_RSS_CAP_KB = int(float(os.environ.get("CRATE_YTDLP_WORKER_RSS_MB") or 400) * 1024)
_MAX_JOBS = int(os.environ.get("CRATE_YTDLP_WORKER_JOBS") or 100)


def _rss_kb():
    """Current resident memory of this process in KB (Linux /proc; ru_maxrss elsewhere)."""
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        pass
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(r // 1024) if sys.platform == "darwin" else int(r)   # bytes on macOS
    except Exception:
        return 0


def _cpu():
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


def _reset_globals():
    """What a fresh CLI process starts without: the process-wide PO token memory cache."""
    try:
        from yt_dlp.extractor.youtube.pot import _registry as _pr
        _pr._pot_memory_cache.value.clear()
    except Exception:
        pass


def _in_cli():
    """The CLI's main() flags itself as the CLI before it runs; so does the worker."""
    try:
        from yt_dlp.globals import IN_CLI
        IN_CLI.value = True
    except Exception:
        try:
            import yt_dlp
            yt_dlp._IN_CLI = True
        except Exception:
            pass


def _warm():
    """Import what a download needs once: the CLI parser, the SoundCloud and YouTube extractors,
    the audio postprocessor. No network."""
    import yt_dlp
    from yt_dlp.postprocessor import FFmpegExtractAudioPP  # noqa: F401
    try:
        y = yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True})
        for k in ("Soundcloud", "Youtube"):
            try:
                y.get_info_extractor(k)
            except Exception:
                pass
        y.close()
    except Exception:
        pass
    try:
        yt_dlp.parse_options(["--quiet", "--ignore-config", "https://example.invalid/x"])
    except BaseException:
        pass


def _job(argv):
    """One CLI run in-process -> (rc, stderr text)."""
    import yt_dlp
    from yt_dlp.utils import DownloadError
    _reset_globals()
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    old_err = sys.stderr
    sys.stderr = err                      # YoutubeDL binds sys.stderr when it is built
    rc = 1
    try:
        try:
            _p, _opts, urls, ydl_opts = yt_dlp.parse_options(list(argv))
            with yt_dlp.YoutubeDL(ydl_opts) as y:
                rc = y.download(urls)
        except SystemExit as e:           # parser.error() exits 2, like the CLI
            code = e.code
            if isinstance(code, int):
                rc = code
            else:
                rc = 1 if code else 0
                if code:
                    err.write("%s\n" % code)
        except DownloadError:
            rc = 1                        # yt-dlp already wrote its ERROR line
        except Exception as e:
            rc = 1
            err.write("ERROR: %s: %s\n" % (type(e).__name__, e))
    finally:
        sys.stderr = old_err
    try:
        err.flush()
        err.seek(0)
        text = err.read()[-8192:]
    except Exception:
        text = ""
    finally:
        err.close()
    return (0 if rc is None else int(rc)), text


def _lower_priority(argv):
    """--nice N: run at niceness N (never raises priority). A lane's pool runs at the lane's
    priority, as the yt-dlp subprocesses a niced lane thread starts inherit it."""
    try:
        if "--nice" in argv:
            want = int(argv[argv.index("--nice") + 1])
            cur = os.getpriority(os.PRIO_PROCESS, 0)
            if want > cur:
                os.nice(want - cur)
    except Exception:
        pass


def main():
    _lower_priority(sys.argv[1:])
    proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)                   # stray prints go nowhere, never into the protocol
    sys.stdout = open(os.devnull, "w")
    _in_cli()
    try:
        _warm()
        import yt_dlp
        ver = getattr(getattr(yt_dlp, "version", None), "__version__", "?")
    except Exception as e:
        proto.write(json.dumps({"id": "fail", "err": "%s: %s" % (type(e).__name__, e)}) + "\n")
        proto.flush()
        return 3
    proto.write(json.dumps({"id": "ready", "pid": os.getpid(), "ver": ver}) + "\n")
    proto.flush()
    jobs = 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            rid, argv = req["id"], req["argv"]
        except Exception:
            continue                      # a garbled line: no reply, the engine times it out
        c0, t0 = _cpu(), time.time()
        rc, text = _job(argv)
        jobs += 1
        rss = _rss_kb()
        bye = bool((_RSS_CAP_KB and rss > _RSS_CAP_KB) or (_MAX_JOBS and jobs >= _MAX_JOBS))
        proto.write(json.dumps({"id": rid, "rc": rc, "err": text, "cpu": round(_cpu() - c0, 3),
                                "wall": round(time.time() - t0, 3), "rss_kb": rss, "jobs": jobs,
                                "bye": bye}) + "\n")
        proto.flush()
        if bye:
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
