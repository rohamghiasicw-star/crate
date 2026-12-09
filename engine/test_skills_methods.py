#!/usr/bin/python3
"""Offline checks for the two skill methods baked in on branch skills-2026-12-09.

CRATE_ASK_I18N (comment-clue-song-id step 4): song asks in any language.
CRATE_CLIP_LEDGER (comment-clue-song-id + adify-clip-harvester): one JSON row per scan.
No network, no Shazam. Run: /usr/bin/python3 test_skills_methods.py
"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E

fails = []


def check(name, got, want):
    ok = got == want
    print("%s  %-58s got=%r" % ("PASS" if ok else "FAIL", name, got))
    if not ok:
        fails.append(name)


ASKS = ["что за трек?", "Трек?", "как называется песня", "canción?", "¿Cómo se llama la canción?",
        "qual o nome da música?", "jaka to nuta?", "bu şarkının adı ne", "lagunya apa?", "这首歌叫什么",
        "曲名は？", "이 노래 뭐예요?", "เพลงอะไรครับ", "ما اسم الاغنية؟", "nombre la de cancion?",
        "как называется этот песня"]
NOT_ASKS = ["Песня: Тает лёд", "трек - Фруктовый 1.0", "这首歌很好听", "she lied?",
            "как зовут этого игрока?", "il nome del giocatore?", "Фруктовый 1.0 - ЭЛЕВЕН ЭЙТ",
            "comment if you like it", "спасибо!"]
for a in ASKS:
    check("ask  " + a, E.is_song_ask(a), True)
for a in NOT_ASKS:
    check("not  " + a, E.is_song_ask(a), False)

# the English reader is unchanged: same answers with the flag on and off
for t in ["what song is this", "song?", "Song Name ?", "What is his name?"]:
    E.ASK_I18N = True
    on = (E.is_song_ask(t), bool(E._C_ASK.search(t)))
    E.ASK_I18N = False
    off = (E.is_song_ask(t), bool(E._C_ASK.search(t)))
    E.ASK_I18N = True
    check("english unchanged  " + t, on, off)

# a sound page whose only ask is Russian: nothing before, the answer now
pool = ["что за трек?",
        ("Фруктовый 1.0 - Элевен Эйт", {"reply": True, "parent": "что за трек?", "likes": 3}),
        ("тоже интересно", {"reply": True, "parent": "что за трек?", "likes": 4})]
check("sound page, Russian ask -> answer", E.crowd_hints(pool, pool="sound"),
      ["Фруктовый 1.0 - Элевен Эйт"])
E.ASK_I18N = False
check("sound page, flag off -> nothing (old)", E.crowd_hints(pool, pool="sound"), [])
E.ASK_I18N = True
# bare chatter under a non-English ask needs an ACK or 2+ likes
check("bare 'круто' under Russian ask refused",
      E._cs_score("круто", {"reply": True, "parent": "что за трек?", "likes": 5})[0], 0)
check("bare 'Тает лёд' with 0 likes refused",
      E._cs_score("Тает лёд", {"reply": True, "parent": "что за трек?"})[0], 0)
check("bare 'Тает лёд' with 5 likes admitted",
      E._cs_score("Тает лёд", {"reply": True, "parent": "что за трек?", "likes": 5})[0] >= 6, True)

# ledger rows (server side)
os.environ["CRATE_CLIP_LEDGER"] = os.path.join(tempfile.mkdtemp(), "ledger.jsonl")
import server as SV
SV.CLIP_LEDGER = os.environ["CRATE_CLIP_LEDGER"]
url = "https://www.tiktok.com/@x/video/7651437319941066005"
SV._clip_ledger(url + "?foo=1", {
    "result": "found", "base_song": "Teach Me How to Dougie", "base_artist": "Cali Swag District",
    "exact": {"title": "Dougie x Only Time (Mashup)", "url": "https://soundcloud.com/a/b", "core": 1.0,
              "fp": 0.8, "speed_label": "slowed ~0.89x"},
    "mashup": True, "comment_hints": ["dougie x only time"], "hints_from_sound_page": True})
SV._clip_ledger(url, {"result": "found", "cached": True})                 # cache hit: no row
SV._clip_ledger(url, {"result": "no_match"})
rows = [json.loads(l) for l in open(SV.CLIP_LEDGER)]
check("ledger rows written (cache hit skipped)", len(rows), 2)
check("ledger confirmed/high", (rows[0]["status"], rows[0]["confidence"]), ("confirmed", "high"))
check("ledger layers", sorted(rows[0]["layers"]), ["background", "mashup"])
check("ledger video id", rows[0]["video_id"], "7651437319941066005")
check("ledger clues", rows[0]["clues"]["comments"], ["dougie x only time"])
check("ledger miss is unresolved", rows[1]["status"], "unresolved")
SV.CLIP_LEDGER = ""
SV._clip_ledger(url, {"result": "no_match"})
check("ledger off writes nothing", len(open(os.environ["CRATE_CLIP_LEDGER"]).read().splitlines()), 2)

print("%d failed" % len(fails))
sys.exit(1 if fails else 0)
