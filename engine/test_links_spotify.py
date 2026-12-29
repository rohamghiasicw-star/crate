"""SPOTIFY TRACK LINK (links._spotify): offline tests, no network.

The Spotify tile lands on the track only when SPOTIFY_CLIENT_ID + SPOTIFY_CLIENT_SECRET are set
AND the search returns a strict title + artist match. Everything else keeps today's search link.
_sp_http is replaced by a fake, so nothing here leaves the machine.

usage: /usr/bin/python3 engine/test_links_spotify.py      exit 0 = all pass
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import links as L   # noqa: E402

FAILS = []


def check(name, cond):
    print("%s  %s" % ("ok  " if cond else "FAIL", name))
    if not cond:
        FAILS.append(name)


def track(tid, name, *artists):
    return {"id": tid, "name": name, "artists": [{"name": a} for a in artists]}


class Fake:
    def __init__(self, items=None, search_status=200, token_status=200, retry_after=0.0):
        self.items, self.search_status, self.token_status = items or [], search_status, token_status
        self.retry_after = retry_after
        self.calls = []

    def __call__(self, url, data=None, headers=None):
        self.calls.append(url)
        if "accounts.spotify.com" in url:
            if self.token_status != 200:
                return self.token_status, None, 0.0
            return 200, {"access_token": "tok", "expires_in": 3600}, 0.0
        if self.search_status != 200:
            return self.search_status, None, self.retry_after
        return 200, {"tracks": {"items": self.items}}, 0.0


def reset(keys=True):
    L._SP.update(tok=None, exp=0.0, cool=0.0, cache={})
    for k in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "CRATE_SPOTIFY_TRACK"):
        os.environ.pop(k, None)
    if keys:
        os.environ["SPOTIFY_CLIENT_ID"] = "id"
        os.environ["SPOTIFY_CLIENT_SECRET"] = "secret"


def spotify_tile(song, artist):
    L._itunes = lambda s, a: None          # keep Apple offline too
    r = L.official_links(song, artist)
    return [l for l in r["links"] if l["kind"] == "spotify"][0], r["links"]


def main():
    # 1. no keys: no Spotify call at all, the search link as before
    reset(keys=False)
    f = Fake([track("A", "Blinding Lights", "The Weeknd")])
    L._sp_http = f
    t, _ = spotify_tile("Blinding Lights", "The Weeknd")
    check("no keys -> search link", t["exact"] is False and "/search/" in t["url"])
    check("no keys -> no HTTP call", f.calls == [])

    # 2. keys + strict match -> the track page, marked exact, same slot (after SoundCloud)
    reset()
    f = Fake([track("LIVE1", "Blinding Lights - Live", "The Weeknd"),
              track("REAL1", "Blinding Lights", "The Weeknd")])
    L._sp_http = f
    t, all_links = spotify_tile("Blinding Lights", "The Weeknd")
    check("strict match -> track url", t["url"] == "https://open.spotify.com/track/REAL1" and t["exact"])
    check("tile order unchanged", [l["kind"] for l in all_links] == ["soundcloud", "spotify", "youtube"])

    # 3. only a different version or a different artist -> search link
    reset()
    L._sp_http = Fake([track("LIVE1", "Blinding Lights - Live", "The Weeknd"),
                       track("COV", "Blinding Lights", "Some Cover Band")])
    t, _ = spotify_tile("Blinding Lights", "The Weeknd")
    check("live / cover only -> search link", t["exact"] is False and "/search/" in t["url"])

    # 4. a slowed name lands on the slowed track, never the plain one
    reset()
    L._sp_http = Fake([track("PLAIN", "Blinding Lights", "The Weeknd"),
                       track("SLOW", "Blinding Lights - Slowed", "The Weeknd")])
    t, _ = spotify_tile("Blinding Lights (Slowed)", "The Weeknd")
    check("slowed -> slowed track", t["url"].endswith("/SLOW"))

    # 5. feat. names and collab artists still match on the lead artist
    reset()
    L._sp_http = Fake([track("FT", "223's (feat. 9lokknine)", "YNW Melly", "9lokknine")])
    t, _ = spotify_tile("223's (feat. 9lokknine)", "YNW Melly & 9lokknine")
    check("feat + collab -> track", t["url"].endswith("/FT"))

    # 6. the Precious Brown case: same title, other artist -> search link
    reset()
    L._sp_http = Fake([track("PB", "223s", "Precious Brown")])
    t, _ = spotify_tile("223's", "YNW Melly")
    check("same title, other artist -> search link", t["exact"] is False)

    # 7. no artist -> no lookup (too loose to be sure)
    reset()
    f = Fake([track("A", "Nights", "Frank Ocean")])
    L._sp_http = f
    check("no artist -> None", L._spotify("Nights", None) is None and f.calls == [])

    # 8. one token for many lookups, and a cached answer costs nothing
    reset()
    f = Fake([track("R", "Golden Brown", "The Stranglers")])
    L._sp_http = f
    L._spotify("Golden Brown", "The Stranglers")
    L._spotify("Golden Brown", "The Stranglers")
    f.items = [track("X", "Iris", "The Goo Goo Dolls")]
    L._spotify("Iris", "The Goo Goo Dolls")
    toks = [c for c in f.calls if "accounts.spotify.com" in c]
    searches = [c for c in f.calls if "api.spotify.com" in c]
    check("one token request", len(toks) == 1)
    check("cached repeat makes no search", len(searches) == 2)

    # 9. 429 -> cool down, search link, no further calls until it ends
    reset()
    f = Fake(search_status=429, retry_after=120)
    L._sp_http = f
    t, _ = spotify_tile("Iris", "The Goo Goo Dolls")
    n = len(f.calls)
    L._spotify("Golden Brown", "The Stranglers")
    check("429 -> search link", t["exact"] is False)
    check("429 -> cool-down holds", len(f.calls) == n and L._SP["cool"] > 0)

    # 10. bad keys (token refused) -> search link
    reset()
    L._sp_http = Fake([track("R", "Iris", "The Goo Goo Dolls")], token_status=400)
    t, _ = spotify_tile("Iris", "The Goo Goo Dolls")
    check("token refused -> search link", t["exact"] is False)

    # 11. an exception inside the lookup never costs the links
    reset()
    def boom(*a, **k):
        raise RuntimeError("network down")
    L._sp_http = boom
    t, all_links = spotify_tile("Iris", "The Goo Goo Dolls")
    check("exception -> search link, row intact", t["exact"] is False and len(all_links) == 3)

    # 12. CRATE_SPOTIFY_TRACK=0 switches it off even with keys
    reset()
    os.environ["CRATE_SPOTIFY_TRACK"] = "0"
    f = Fake([track("R", "Iris", "The Goo Goo Dolls")])
    L._sp_http = f
    t, _ = spotify_tile("Iris", "The Goo Goo Dolls")
    check("flag off -> search link, no call", t["exact"] is False and f.calls == [])

    reset(keys=False)
    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
