"""CRATE_HEARD_CLAUSE (acc-1230): another line of the speech over a song, searched with the song's name. No network, no audio."""
import os, sys, time
for k in [k for k in os.environ if k.startswith("CRATE_")]:
    os.environ.pop(k)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E

n = [0, 0]


def ok(what, cond):
    n[0 if cond else 1] += 1
    if not cond:
        print("FAIL:", what)


def segs(text, p=.9, low=()):
    """whisper.cpp's shape: one segment, a token a word or mark"""
    import re
    toks = [dict(text=t if re.match(r"[.,!?;:]", t) else " " + t, p=.1 if t.lower() in low else p) for t in re.findall(r"[\w'’-]+|[.,!?;:]|[♪]|\[[^\]]*\]", text)]
    return [dict(text=" " + text, tokens=toks)]


G = "I rather enjoy settling things by force. Don't interfere. Stay back. No matter what it takes, I will have what I want."
cl = lambda t, song="ISC06 (Slowed)", **k: [q for q, _t in E.heard_clauses(segs(t, **{x: k.pop(x) for x in ("p", "low") if x in k}), song, **k)]
ok("off by default", not E.HEARD_CLAUSE)
ok("Griffith: the last clause first, a long sentence cut at its comma", cl(G) == ["i will have what i want", "no matter what it takes"])
ok("the line already searched is not searched twice", cl(G, line="i will have what i want") == ["no matter what it takes", "i rather enjoy settling things by force"])
ok("two at most, three words or more, each once", cl("One two three. One two three. Go now. Four five six. Seven eight nine.") == ["seven eight nine", "four five six"])
ok("nine words and no comma: whole; ten: not", cl("a1 b1 c1 d1 e1 f1 g1 h1 i1.") == ["a1 b1 c1 d1 e1 f1 g1 h1 i1"] and cl("a1 b1 c1 d1 e1 f1 g1 h1 i1 j1.") == [])
ok("a clause whisper isn't sure of is left out", cl("I will have what I want.", p=.5) == [] and cl("Sub zero wins today.", low=("zero", "wins")) == [])
ok("sung lines, the song's lyrics and its title are left out", cl("♪ I will have what I want ♪") == [] and cl("It's always a good time.", "Good Time", lyrics="Whoa\nIt's always a good time\nWhoa") == []
   and cl("Break the rules.", "Break the Rules") == [])
ok("a number with a comma isn't cut in two", cl("I won 8,000 dollars that day.") == ["i won 8000 dollars that day"])
ok("nothing heard, nothing asked", E.heard_clauses([], "x") == [] and E.heard_clauses(None, "x") == [])

T = lambda c, title, song: E._clause_said(E._heard_toks(c), E._heard_toks(title), [w for w in E._heard_toks(E._clause_song(song)) if w not in E.ORIGINAL_WORDS])
W = "i will have what i want"
ok("the clause and the song", T(W, "I will have what i want (Griffith) x ISC06 (super slowed)", "ISC06 (Slowed)") and T("got the people saying", "Fergie - L.A.Love | LA got the people sayin", "L.A.LOVE (La La)"))
ok("the clause alone, all of it and little else", T("man learning russian is hard now", "19 Russian words (Man, learning Russian is hard.)", "Кошка у окошка"))
ok("not three words of it without the song", not T(W, "I will have revenge", "ISC06") and not T("i'm not a good one", "Not a good day at all for anyone here my friends", "STRUCT"))
ok("not the song's own title", not T("this means that i'm not alone", "Calvin Harris - I'm Not Alone (Official Video)", "I'm Not Alone (Radio Edit)"))
ok("not two words", not T(W, "what want ISC06", "ISC06"))

SC, YT = "https://soundcloud.com/a/%s", "https://www.youtube.com/watch?v=%s"
f = lambda u, title, rank, d=170, q=W, yt=False, tier="clause": (dict(url=(YT if yt else SC) % u, title=title, duration=d, source="youtube" if yt else "soundcloud", clause=q), tier, 2 if yt else 1, rank)
C = [(W, E._heard_toks(W)), ("no matter what it takes", E._heard_toks("no matter what it takes"))]
R = lambda found, pool=(), skip=(), taken=(), cap=E.HEARD_CLAUSE_DL, yt=1: [c["url"].split("/")[-1].split("=")[-1] for c in E.clause_rows(found, C, list(pool), set(skip), set(taken), "ISC06 (Slowed)", cap, yt)]
real = [f("gab", "I will have what I want. - Griffith x ISC06", 1, 155.8), f("obl", "I will have what i want (Griffith) x ISC06 (super slowed)", 2, 170.0),
        f("A3KzKOoxJmI", "I will have what I want. - Griffith x ISC06", 1, 156, yt=True)]
ok("both SoundCloud uploads; the first one's YouTube copy is not a third", R(real) == ["gab", "obl"])
ok("one of its own at most when the song isn't named", R([f("x%d" % i, "I will have what I want %d" % i, i) for i in range(4)]) == ["x0"])
ok("one YouTube row", R([f("y%09d%d" % (0, i), "I will have what I want ISC06 v%d" % i, i, yt=True) for i in range(3)]) == ["y0000000000"])
ok("not a set, a snippet of 11 s, or another lane's row", R([f("l", real[1][0]["title"], 1, 5000), f("s", real[1][0]["title"], 1, 11), f("o", real[1][0]["title"], 1, tier="line")]) == [])
seen = dict(url=SC % "obl", title="t", _done=True)
ok("not one the hunt has scored, is about to, or another lane took", R(real[1:2], pool=[seen]) == [] and R(real[1:2], taken=[E._heard_url(SC % "obl")]) == []
   and (lambda p: R(real[1:2], pool=[p], skip=[id(p)]))(dict(url=SC % "obl", title="t")) == [])
got = E.clause_rows(real[1:2], C, [], set(), set(), "ISC06", 3, 1)[0]
ok("a row says where it came from", got["recall_why"] == "heard:clause" and got["heard_lane"] and got["mashup_new"])


def search(on, text=G, song="ISC06 (Slowed)"):
    asked = []
    keep = {k: getattr(E, k) for k in ("_sc_api_search_short", "_sc_api_search", "_run_search", "whisper_segs", "_heard_lyrics", "HEARD_CLAUSE")}
    rows = [dict(c) for c, *_x in real[:2]]
    E._sc_api_search_short = lambda q: asked.append(q) or (rows if q == W + " isc06" else [])
    E._sc_api_search = lambda q: []
    E._run_search = lambda spec: asked.append("yt " + spec[2]) or []
    E.whisper_segs, E._heard_lyrics, E.HEARD_CLAUSE = (lambda *a, **k: segs(text)), (lambda *a: None), on
    try:
        h = E._HeardSearch("clip", song, "YOUTHISENDING")
        h.wait(time.time() + 5)
        got = h.pick([], set(), 19.5)
        h.said = h.info().get("clauses")
        return h, asked, got
    finally:
        for k, v in keep.items():
            setattr(E, k, v)


h, asked, (rows, why, per) = search(True)
ok("on: asked with the song's name, on both sites", W + " isc06" in asked and "yt " + W + " isc06" in asked and "no matter what it takes isc06" in asked)
ok("on: its rows go first", [c["url"] for c in rows[:2]] == [SC % "gab", SC % "obl"] and why.endswith("clause:2") and h.said[0] == W)
ok("a second look brings nothing twice", h.pick([], set(), 19.5)[0] == [])
h0, asked0, (rows0, why0, per0) = search(False)
ok("off: the same searches and log as before", not any(W in q for q in asked0) and "clause" not in why0 and h0.said is None and rows0 == [])
ok("no song name, no clause search", not any("clause" == p[1] for p in search(True, song="")[2][2]))
print("test_heard_clause: %d passed, %d failed" % tuple(n))
sys.exit(1 if n[1] else 0)
