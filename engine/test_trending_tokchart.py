"""TRENDING = REAL TIKTOK CHARTS (trending_tiktok): offline tests on saved tokchart tables.

tokchart redesigned its pages (seen 2026-12-18): the old homepage parser read 0 rows, so every
Trending row came from the Apple Music playlist. The tab now reads tokchart's TikTok SONG charts
(the user's country, the other English-language charts, then global) and discover.py reads the
SOUND charts. Fixtures in testdata/trending/ are the <table> of each page as fetched 2026-12-18.
Nothing here touches the network: page fetches and iTunes lookups are faked.

usage: /usr/bin/python3 engine/test_trending_tokchart.py      exit 0 = all pass
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import trending_tiktok as T   # noqa: E402

FIX = os.path.join(HERE, "testdata", "trending")
FAILS = []


def check(name, cond):
    print("%s  %s" % ("ok  " if cond else "FAIL", name))
    if not cond:
        FAILS.append(name)


def fixture(name):
    return open(os.path.join(FIX, name), encoding="utf-8").read()


def fake_get(fetched, fail=()):
    def get(url, timeout=25):
        fetched.append(url)
        tail = url[len(T.TOKCHART_URL):]
        if tail in fail:
            raise RuntimeError("HTTP Error 503")
        names = {"tiktok-trending-songs": "songs_global.html", "": "sounds_home.html"}
        for c in ("united-states", "canada", "uk", "australia"):
            names["tiktok-trending-songs/" + c] = "songs_%s.html" % c
            names["tiktok-trending-sounds/" + c] = "sounds_%s.html" % c
        n = names.get(tail)
        if not n or not os.path.exists(os.path.join(FIX, n)):
            raise RuntimeError("HTTP Error 404 (%s)" % tail)
        return fixture(n)
    return get


def main():
    # 1. one song chart parses to its 10 free rows, in order, with cover art and no numbers
    us = T._parse_song_chart(fixture("songs_united-states.html"), "united-states")
    check("US song chart: 10 rows", len(us) == 10)
    check("US song chart: rank 1 is Last Christmas by Wham!",
          us and us[0]["title"] == "Last Christmas" and us[0]["by"] == "Wham!")
    check("US song chart: cover art only from a catalogue CDN, 7 of 10 rows carry it",
          all(("mzstatic.com" in r["art"]) or r["art"] == "" for r in us) and sum(bool(r["art"]) for r in us) == 7)
    check("US song chart: paywalled numbers never read", all(r["plays_or_uses"] is None for r in us))
    check("US song chart: rows link a TikTok search until resolved",
          all(r["url"].startswith("https://www.tiktok.com/search?q=") and r["need_url"] for r in us))

    # 2. fetch(): 20 rows, all tokchart, US chart first, then Canada, then the UK; Apple untouched
    fetched, apple_called = [], []
    rows = T.fetch(limit=20, region="US", get=fake_get(fetched),
                   apple=lambda region: apple_called.append(region) or [])
    check("fetch: 20 rows", len(rows) == 20)
    check("fetch: every row is a real TikTok chart row", all(r["src"] == "tokchart" for r in rows))
    check("fetch: US chart rows come first, in chart order",
          [r["title"] for r in rows[:10]] == [r["title"] for r in us])
    check("fetch: Apple playlist not used when the charts fill the list", apple_called == [])
    check("fetch: stops once full (3 pages, not 5)", len(fetched) == 3)
    keys = [T._dedupe_key(r) for r in rows]
    check("fetch: no repeated song", len(keys) == len(set(keys)))
    check("fetch: ranks 1..20", [r["rank"] for r in rows] == list(range(1, 21)))

    # 3. Canada first for a Canadian user
    rows_ca = T.fetch(limit=10, region="CA", get=fake_get([]), apple=lambda r: [])
    ca = T._parse_song_chart(fixture("songs_canada.html"), "canada")
    check("fetch CA: Canada's chart leads", [r["title"] for r in rows_ca] == [r["title"] for r in ca])

    # 4. a chart that fails is skipped, the next one fills in
    fetched = []
    rows = T.fetch(limit=20, region="US", get=fake_get(fetched, fail=("tiktok-trending-songs/united-states",)),
                   apple=lambda r: [])
    check("fetch: US down -> still 20 real chart rows", len(rows) == 20 and all(r["src"] == "tokchart" for r in rows))

    # 5. every tokchart page down -> the Apple playlist is the fallback (and only then)
    apple_rows = [{"title": "Iris", "by": "The Goo Goo Dolls", "plays_or_uses": None,
                   "url": "https://music.apple.com/us/album/x/1?i=2", "art": "a", "kind": "", "src": "applemusic"}]
    rows = T.fetch(limit=20, get=lambda url, timeout=25: (_ for _ in ()).throw(RuntimeError("down")),
                   apple=lambda r: list(apple_rows))
    check("fetch: tokchart down -> Apple fallback rows", [r["src"] for r in rows] == ["applemusic"])

    # 6. the sound charts keep real TikTok sound ids (discover.py needs them)
    home = T._parse_sound_chart(fixture("sounds_home.html"))
    check("sound chart (home): 10 rows", len(home) == 10)
    check("sound chart (home): TikTok sound urls",
          all(r["url"].startswith("https://www.tiktok.com/music/x-") for r in home))
    check("sound chart (home): Song column read (Last Christmas by Wham! on row 4)",
          any(r["song"] == "Last Christmas (Single Version)" and r["song_by"] == "Wham!" for r in home))
    uss = T._parse_sound_chart(fixture("sounds_united-states.html"), "united-states")
    check("sound chart (US page): rows with sound ids and 'by' stripped",
          len(uss) == 10 and all(r["url"].startswith("https://www.tiktok.com/music/x-") for r in uss)
          and not any(r["by"].startswith("by ") for r in uss))
    snd = T.fetch_sounds(limit=40, get=fake_get([]))
    want = len({r["url"] for r in home + uss})
    check("fetch_sounds: home + US pages, deduped (%d unique)" % want,
          len(snd) == want and len({r["url"] for r in snd}) == want)

    # 7. resolve_rows: an Apple track page replaces the TikTok search only on a same-version match
    calls = []

    def fake_itunes(url, timeout=5):
        calls.append(url)
        if "DOD" in url:
            res = [{"trackName": "DOD (Sped Up)", "artistName": "JT",
                    "trackViewUrl": "https://music.apple.com/us/album/dod-sped-up/1?i=11&uo=4", "artworkUrl100": ""},
                   {"trackName": "DOD", "artistName": "JT",
                    "trackViewUrl": "https://music.apple.com/us/album/dod/1?i=12&uo=4", "artworkUrl100": ""}]
        elif "Last%20Christmas" in url:
            res = [{"trackName": "Last Christmas", "artistName": "Wham!",
                    "trackViewUrl": "https://music.apple.com/us/album/last-christmas/2?i=21&uo=4", "artworkUrl100": ""}]
        else:
            res = []
        return json.dumps({"results": res})

    real_get = T._get
    T._get = fake_itunes
    T._RESOLVED.clear()
    try:
        rows = [dict(r) for r in us]
        rows.append({"title": "DOD", "by": "JT", "plays_or_uses": None, "url": "https://www.tiktok.com/search?q=DOD+JT",
                     "art": "https://is1-ssl.mzstatic.com/x.jpg", "kind": "", "src": "tokchart", "need_url": True})
        out = T.resolve_rows(rows)
    finally:
        T._get = real_get
    by_t = {r["title"]: r for r in out}
    check("resolve: chart rows are never dropped, even with no cover and no iTunes answer", len(out) == 11)
    check("resolve: a coverless chart row keeps its name and the TikTok search",
          by_t.get("Ye Jindagi", {}).get("url", "").startswith("https://www.tiktok.com/search?q="))
    check("resolve: Last Christmas opens its Apple track page (?i= kept, &uo= dropped)",
          by_t["Last Christmas"]["url"] == "https://music.apple.com/us/album/last-christmas/2?i=21")
    check("resolve: DOD opens the plain DOD, not DOD (Sped Up)",
          by_t["DOD"]["url"] == "https://music.apple.com/us/album/dod/1?i=12")
    check("resolve: no iTunes agreement keeps the TikTok search link",
          by_t["Just A Dream"]["url"].startswith("https://www.tiktok.com/search?q="))
    check("resolve: need_url never reaches the page", not any("need_url" in r for r in out))

    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
