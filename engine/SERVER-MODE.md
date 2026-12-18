# Server mode (the Linux droplet) lives in this repo

Since 2026-09-30 the one-server changes that used to ship as `server-kit/server.diff` are part of
the engine itself. Every one of them is switched on only by an environment variable that the
server's `/etc/addify/engine.env` sets. With none of them set (the Mac), every path runs exactly as
before: no scan gate, no drain, no Shazam pacing, no process-group kill, no tally, no `server`
block on `/health`, and the page's server-only paths stay off because they key on that block.

So the server runs plain repo HEAD, and a ship reaches it with
`~/addify-harness/server-kit/deploy-head.sh <IP>` (DEPLOY-HEAD.md beside it).

## The switches (all OFF when unset)

| variable | file | what it turns on |
|---|---|---|
| `CRATE_SHAZAM_PACE=1` (+ `_N`, `_WINDOW_S`, `_MAX_WAIT_S`, `_SCAN_WAIT_S`, `_TAIL_S`, `CRATE_SHAZAM_429_BACKOFF_S`) | find_song.py | shazamio paced to N calls per window, one-shot client, a refusal or network failure is "busy", never "No match". Needs `CRATE_SHAZAM_BACKEND=shazamio` |
| `CRATE_KILL_PGROUP=1` | crate_engine.py | a timed-out yt-dlp takes its ffmpeg with it; per-scan download tally (`ScanTally`) |
| `CRATE_TIKWM_GAP_S`, `CRATE_TIKWM_MAX_WAIT_S` | crate_engine.py | box-wide spacing of tikwm requests |
| `CRATE_YTDLP_BIN` | crate_engine.py | which yt-dlp binary (no Homebrew on Linux) |
| `CRATE_YT_COOKIES_FILE` / `CRATE_YT_COOKIES_FILES` (comma list, one throwaway login per file; each its own caps, pause and expiry, rows go round-robin) (+ `CRATE_YT_CK_PER_SCAN`, `CRATE_YT_CK_PER_HOUR`, `CRATE_YT_COOKIES_CLIENTS`) | crate_engine.py, server.py | a YouTube candidate whose normal download failed gets one retry with a throwaway login's cookies.txt (first 2 YouTube rows per scan, 60 an hour, env can only lower them); idle while the file is missing; `yt_cookies` on `/health`. `test_yt_cookie_file.py` |
| `CRATE_DATA_DIR` | server.py | feedback and review notes outside the code folder |
| `ADDIFY_SCAN_SLOTS` (+ `_QUEUE_MAX`, `_QUEUE_WAIT_S`, `ADDIFY_EDITS_WAIT_S`, `ADDIFY_EDITS_RESERVE_S`, `ADDIFY_BUSY_RETRY_S`, `ADDIFY_SCAN_DEADLINE_S`) | server.py | the scan gate, one scan per clip (joins), the busy answer |
| `ADDIFY_DRAIN_S`, `ADDIFY_TMP_SWEEP` | server.py | SIGTERM drains running scans, then sweeps temp audio |
| `ADDIFY_ADMIT_CPU_PSI` | server.py | a second scan starts only under this CPU pressure |
| `ADDIFY_STARVE_MIN_KILLS`, `ADDIFY_STARVE_FRAC`, `ADDIFY_STARVE_EVIDENCE`, `ADDIFY_STARVE_HUNT_S` | server.py | starved hunts answer busy and are not cached |
| `ADDIFY_SLOT_MAX_S` | server.py | slot watchdog, `hung` on `/health` |
| `ADDIFY_NAME_FALLBACK=1` | server.py | a Shazam refusal in phase 1 no longer throws away a song the scan already named (5+ answers, no rival, two windows or an as-posted hit, or a credit/comment naming it); with no usable answer the platform credit, caption, hashtags or a catalogue-confirmed comment name it; busy only when none does. Never cached (`shazam_partial`). NAMING.md |
| `ADDIFY_NAME_SPLIT` (default on; `0` = off) | server.py | under NAME_FALLBACK: a throttled scan whose answers split across 2-3 songs keeps its name when the split is coherent (5+ answers, fp on the most windows and heard both as posted and at a counter-speed at one clip speed, every other song on 2+ windows at one speed, at most one stray, no shared title words); anything else stays busy as before. `_nf_split`, test_name_split.py |
| `ADDIFY_SCAN_RESULT_S` | server.py | a finished hunt is kept this long for the page's own `?scan=<id>`, so its `/edits` fallback replays it instead of scanning again |
| `CRATE_PHONE_HUNT=1` | phone_probes.py, server.py | `/edits` and `/edits/stream` bind the page's `?kit=` too (`/health` phone_probes.hunt tells the page), so a hunt that must name the song again asks the phone |
| `CRATE_PHONE_FETCH=1` (`CRATE_PHONE_FETCH_WAIT_S` 5, `_TTL_S` 180, `_MAX_MB` 80) | phone_fetch.py, ig.py, crate_engine.py, server.py | an app build with `ADDIFY_NATIVE.igfetch` reads the public Instagram reel on the phone (embed, then logged-out GraphQL) and the page POSTs it to `/phonefetch?pf=`; `/base?pf=` waits up to WAIT_S for it after the reel cache misses, accepts only an Instagram CDN video for the scanned shortcode and media id, downloads it itself, and reads the reel the old way on anything else. tlog `ig_route` route=phone, `ig_phone` misses. A phone-fetched answer is never cached or shared (`_phone_fetched`). Off: no `/health` block, `/phonefetch` 404, no pf bound |
| `CRATE_PUSH=1` (`CRATE_PUSH_APNS_KEY` .p8 path, `_APNS_KEY_ID`, `_APNS_TEAM_ID`, `_APNS_TOPIC` com.addify.app, `CRATE_PUSH_FCM_SA` service-account JSON path, `_AFTER_S` 15, `_TTL_S` 900, `_RESULT_TTL_S` 7200) | push.py, server.py, crate.html | "we'll notify you when the exact edit is found": an app build with `ADDIFY_NATIVE.push` streams the hunt with `?pn=`; after AFTER_S the tracker offers "Go back to scrolling"; the app POSTs its device token to `/push/arm`; when the hunt's stream worker ends, ONE push goes out (APNs HTTP/2 ES256 or FCM HTTP v1) and the token is dropped; `/push/result?pn=` serves the finished answer for the tap; `/push/forget` when the user comes back. RAM only, tokens logged as 6 chars. tlog `push_arm`, `push_sent`, `push_forget`, `push_config`. Off: no `/health` block, `/push/*` 404, no pn bound. On without a key: `/health` push apns/fcm false and the page shows nothing |
| `CRATE_PUSH_ASK_EARLY=1` (needs `CRATE_PUSH=1`; `CRATE_PUSH_EARLY_HOLD_S` 5) | push.py, crate.html | since app 1.1 the push reached 1 of 34 users who left a hunt (permission was only asked from "Go back to scrolling"). With this flag `/health` push carries `ask_early: true` and the page arms every hunt while the user still watches, once the song card is on screen (0.7 s after the reveal): it reads `{type:'status'}` from the app (no prompt), then never decided = arm `ask:true, leave:false` once per phone (localStorage `addify-push-asked`, Apple's own prompt), allowed = arm `ask:false, leave:false` every hunt, denied = nothing. Every send then waits HOLD_S so the page's `/push/forget` on seeing the end in the app lands first (tlog `push_forget` gains `done`). No new words on screen. Off: no `ask_early` key, sends at once, page unchanged |

## When you change engine code

- Keep every server branch behind its switch. Never make one of these paths run with the switch unset.
- The proofs, all offline: `server-kit/tests/mac_paths.py <new engine> <previous engine>` (the Mac
  paths are unchanged), `test_pacer.py`, `test_gate.py`, `test_starve.py` (the server paths work),
  and this folder's `test_*.py`. deploy-head.sh runs them on the box before it switches.

## Speed fixes 1 and 2 (2026-10-07): fix 1 ON by default, fix 2 in MEASURE mode by default (review 2026-10-15), each with a switch

Not server-mode switches: these run on the Mac too. Off switches and knobs:

| variable | file | what it does |
|---|---|---|
| `CRATE_VID_CACHE=0` | server.py, vidcache.py | turns off the video-keyed answer store (fix 1): no lookups, no saves, and `/health` says `vid_cache: false`, so the page stops answering from its device copies too |
| `CRATE_VID_TTL_DAYS` (90), `CRATE_VID_EPOCH` (`vid1`), `CRATE_VID_MAX` (20000), `CRATE_VID_DEAD_RECHECK_S` (3600) | vidcache.py, server.py | lifetime from creation; bump the epoch to drop every saved answer at once; size cap; how often a saved upload's page is re-checked (oEmbed 404 = gone) |
| `CRATE_PHONE_POOL_VOUCH=0` (default on) | server.py | turns off CACHE 1217's server vouch for phone-named answers: with it on, a phone-named answer (never a phone-fetched clip) is shared like a server-named one when rows the server downloaded and scored against the clip it fetched name the song (`fp_raw` > `CRATE_FP_FLOOR` 0.62, core >= 0.62, `_closest_usable`, every credited artist named, no link in the phone's text, one song): confirmed answers go in the video store (`vid_store why=phone_pool`), unsure ones get the soft hold; phone links and art scrubbed. `test_cache_1217.py` |
| `CRATE_NAME_CACHE=0` (default on), `CRATE_NAME_TTL_DAYS` (7) | server.py | turns off CACHE 1217's name rows: a budget-cut (`hunt_budget`) or unsure answer keeps only its song name (never the answer); the next `/base` of the reel answers with it at once (`name_hit`, `edits_pending`, tlog `scan_path path=name`), and the page's `/edits` runs the whole scan again (no parked session), with the `/base`'s `?pf=` phone read carried over (relays, patience and the paid route are inside `ig.get_reel` as always); if that scan cannot read the reel, is refused (busy, no gate slot, starved) or names nothing, the user keeps the name as a finished named answer with no hunt (`name_rescue`, tlog `name_rescue`), stored nowhere. Phone-named names only with the server vouch above. Dropped by any X, a correction, an admin delete, a starved hunt or a full answer; on disk under `CRATE_VID_EPOCH`. tlog `name_store` / `name_skip` / `name_drop` |
| `CRATE_CHECK_TRUSTED_ONLY=0` (default on) | server.py | turns off owners-only check marks (17 Dec 2026): with it on (and the owner lock on), only Roham's or Konnor's check mark saves or locks an answer; anyone else's is feedback only (`check_lock why=feedback_only`). Off: the 2026-12-11 vote |
| `ADDIFY_ADMIN_KEYS` (`name:sha256hex,...`) | server.py | `/admin/cache` (peek, list) and `/admin/cache/delete` answer only on the box (loopback, no tunnel headers) or with `X-Addify-Admin: <key>` |
| `CRATE_FAST_ORIGINAL` (`measure`) / `on` / `off` | server.py, fastorig.py | fix 2's plain-original fast path. `measure` (the default) takes the fast decision on its own thread (the hunt never waits for it), always runs the full hunt, and logs `orig_score`, `orig_ref_unread` (an early studio check nobody read) and `fast_measure` (would-fast scans: does the full answer match the fast one, agree / why). `on` answers fast; turn it on only after the five-clip gate passes twice in ABAB order on a backend whose Shazam is not partial, with real plain originals taking the fast path and `fast_measure` reading agree on real traffic. `off` = no scoring at all |
| `CRATE_ORIGINAL_MIN` (80) | fastorig.py | the original-confidence threshold; the fast path also needs every located studio reading in its clean band (fp >= 0.70, \|slope\| <= 0.20, and the edit meter read and inside its bands) whatever the score; no partial credit |
| `CRATE_ORIG_BASS_DB` (1.0), `CRATE_ORIG_TAIL` (0.05), `CRATE_ORIG_MOD_DB` (0.5), `CRATE_ORIG_BASS_DELTA` (1.0) | fastorig.py, origref.py | the edit meter's bands on the located stretch (review D1): \|50-160 Hz level vs studio\| dB, reverb / echo tail ratio, level movement dB (8D, pumping), verify bass_delta dB; outside a band = veto (`ref_bass` / `ref_reverb` / `ref_8d`), meter unread = full hunt |
| `CRATE_FAST_SHADOW` (0.10) | server.py | share of fast answers whose full hunt runs in the background (never shown to that scan), logged as `fast_shadow`; when its answer differs from the fast one (any crown, a speed, a mashup, a not-sure list), and the server's starve guards pass (`_hunt_starved`, `ADDIFY_STARVE_HUNT_S`), its answer replaces the saved fast answer in the URL, sound and video stores (`fast_replace`), only where that row is still the fast one or empty, and never under a correction filed meanwhile; a fast answer the net checks is not kept on any phone (`vid_ok` false, `uncached`) and is not put in the video store until the net agrees (`_fast_confirm`: only while its URL row is still that answer, the video row is empty and no correction is on file); a net that cannot start deletes its clip copy and releases its slot |
| `CRATE_ORIG_REF_WAIT_S` (3.0) | server.py | longest the fast decision waits for the studio-recording check (in `on` mode the hunt waits with it; in `measure` it never does); a late check means the full hunt |

Pre-warm a list of links (run on the box): `/opt/addify/venv/bin/python prewarm.py --file links.txt`.
Delete one saved answer (on the box): `curl -X POST -d '{"key":"<link or tt:/ig: key>"}' http://127.0.0.1:8788/admin/cache/delete`.
The studio-recording check runs in a child process (`origref.py`), so a running scan cannot slow it.
Tests: `test_vidcache.py`, `test_vid_server.py`, `test_fastorig.py`.
