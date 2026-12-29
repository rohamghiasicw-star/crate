"""APPLE MUSIC LINK (links._itunes): offline tests, no network.

Strict first (same base title, same version words, lead artist agrees): the tile opens the track
itself (?i=<id> kept). No strict row: the old loose match and the album page, as before, but never
a row that names a different version. links._get is replaced by a fake that answers with
iTunes-shaped JSON; case 1 is the real first three rows iTunes returned on 18 Dec 2026.

usage: /usr/bin/python3 engine/test_links_apple.py      exit 0 = all pass
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import links as L   # noqa: E402

FAILS = []


def check(name, cond, got=None):
    print("%s  %s%s" % ("ok  " if cond else "FAIL", name, "" if cond else "   got: %r" % (got,)))
    if not cond:
        FAILS.append(name)


def row(track, artist, coll_id, track_id, preview="p"):
    slug = track.lower().replace(" ", "-").replace("(", "").replace(")", "")
    return {"trackName": track, "artistName": artist,
            "trackViewUrl": "https://music.apple.com/us/album/%s/%s?i=%s&uo=4" % (slug, coll_id, track_id),
            "previewUrl": "https://audio-ssl.itunes.apple.com/%s/%s.m4a" % (preview, track_id),
            "artworkUrl100": "https://is1-ssl.mzstatic.com/x/100x100bb.jpg"}


# iTunes search "The Weeknd Blinding Lights", entity=song, 18 Dec 2026, first three rows in order
BLINDING = [row("Blinding Lights (Remix)", "The Weeknd & ROSALÍA", 1542842760, 1542842761),
            row("Blinding Lights", "The Weeknd", 1499378108, 1499378607),
            row("Blinding Lights", "The Weeknd", 1505683705, 1505683988)]


def answer(rows):
    calls = []

    def get(url):
        calls.append(url)
        return {"results": list(rows)}
    L._get = get
    return calls


def main():
    # 1. the reported bug: plain Blinding Lights must open the After Hours track, not the remix single
    answer(BLINDING)
    h = L._itunes("Blinding Lights", "The Weeknd")
    check("Blinding Lights -> the After Hours track, with its track id",
          h and h["url"] == "https://music.apple.com/us/album/blinding-lights/1499378108?i=1499378607", h)
    check("Blinding Lights never opens the Remix / ROSALIA single",
          h and "remix" not in h["url"] and "ROSAL" not in (h.get("artist") or ""), h)
    check("Blinding Lights: strict match, its own preview",
          h and h["strict"] is True and h["preview"].endswith("/1499378607.m4a"), h)

    # 2. only the remix comes back: no link at all (a known different version is not "unsure")
    answer(BLINDING[:1])
    check("only the remix in the results -> None", L._itunes("Blinding Lights", "The Weeknd") is None)

    # 3. asking for the remix gets the remix track
    answer(BLINDING)
    h = L._itunes("Blinding Lights (Remix)", "The Weeknd")
    check("Blinding Lights (Remix) -> the remix track", h and h["url"].endswith("/1542842760?i=1542842761"), h)

    # 4. a slowed name only takes a slowed track
    answer([row("Golden Brown", "The Stranglers", 1, 11), row("Golden Brown (Slowed)", "The Stranglers", 2, 22)])
    h = L._itunes("Golden Brown - Slowed", "The Stranglers")
    check("slowed asked -> the slowed track", h and h["url"].endswith("/2?i=22"), h)

    # 5. the Precious Brown case still fails: same title, other artist
    answer([row("223s", "Precious Brown", 3, 33)])
    check("same title, other artist -> None", L._itunes("223's", "YNW Melly") is None)

    # 6. unsure falls back to today's behaviour: no artist given -> loose title match, album page
    answer(BLINDING)
    h = L._itunes("Blinding Lights", None)
    check("no artist -> today's loose match, album page without the track id, never the remix",
          h and h["strict"] is False and h["url"] == "https://music.apple.com/us/album/blinding-lights/1499378108", h)

    # 7. unsure falls back too when the names only roughly agree (accent folded away by _norm)
    answer([row("Halo", "Beyoncé", 4, 44)])
    h = L._itunes("Halo", "Beyonce")
    check("rough artist agreement -> today's loose match and album page",
          h and h["strict"] is False and h["url"] == "https://music.apple.com/us/album/halo/4", h)

    # 8. feat. in the title and a collab artist string still match strictly
    answer([row("Mood (feat. iann dior)", "24kGoldn", 5, 55)])
    h = L._itunes("Mood (feat. iann dior)", "24kGoldn & iann dior")
    check("feat + collab -> strict track", h and h["strict"] and h["url"].endswith("/5?i=55"), h)

    # 9. official_links puts the strict track page in the Apple tile, marked exact
    answer(BLINDING)
    os.environ.pop("SPOTIFY_CLIENT_SECRET", None)
    r = L.official_links("Blinding Lights", "The Weeknd")
    apple = [l for l in r["links"] if l["kind"] == "apple"]
    check("official_links: Apple tile is the track page, exact",
          apple and apple[0]["exact"] and apple[0]["url"].endswith("?i=1499378607"), r["links"])
    check("official_links: preview is the matched track's", r["preview"].endswith("/1499378607.m4a"), r["preview"])

    # 10. _apple_track_url keeps only the track id
    check("track url keeps ?i=, drops uo/ls",
          L._apple_track_url("https://music.apple.com/us/album/x/1?uo=4&i=9&ls=1") ==
          "https://music.apple.com/us/album/x/1?i=9")
    check("track url with no id -> album page",
          L._apple_track_url("https://music.apple.com/us/album/x/1?uo=4") == "https://music.apple.com/us/album/x/1")

    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
