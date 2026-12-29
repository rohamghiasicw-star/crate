#!/bin/bash
# SPARE-TIME REEL FINDING (Roham, Telegram 949, 26 Sep: "find reels in its spare time on a
# schedule to stay warm, send the top 5 doubtful here"). NOT INSTALLED: nothing schedules this
# until Roham says so. Two halves, because the scans and the Telegram sender live on different
# machines:
#
#   box   on the TEST BOX at night. discover.py queues fresh clips off tokchart's trending
#         sound charts (network reads only, no Shazam), then run_batch.py scans them one at a
#         time against the box's OWN lab engine, with its Shazam health gates. Holds
#         /root/lab-lock for the whole run, so it never shares the box's Shazam quota with
#         another lab (one Shazam-scanning lab per IP). Refuses to run on live.
#   mac   on the Mac in the morning. Copies the newest run file off the box and sends the 5
#         most doubtful clips to Roham's DM with tg.py (the Mac holds the bot's env file and
#         the tglisten consumer that collects the taps). A quarantined run sends nothing.
#
# Suggested schedule once approved: box at 08:30 UTC (03:30 Eastern, quiet hours), mac at
# 13:00 UTC. Example cron line on the box:
#   30 8 * * * /opt/addify/lab-daily/daily/spare_time.sh box >> /var/log/addify-spare.log 2>&1
# and a launchd StartCalendarInterval job on the Mac running `spare_time.sh mac`.
set -euo pipefail

MODE="${1:-}"
REPO="${ADDIFY_DAILY_REPO:-/opt/addify/lab-daily}"         # a checkout of this repo
ENGINE="${ADDIFY_ENGINE:-http://127.0.0.1:8990}"            # the box's lab engine, never live
TAKE="${ADDIFY_DAILY_TAKE:-8}"
BOX="${ADDIFY_DAILY_BOX:-root@165.22.231.221}"
LIVE_IP="161.35.185.80"

case "$MODE" in
box)
  # Never on live: not by its address, not by its engine.
  if hostname -I 2>/dev/null | tr ' ' '\n' | grep -qx "$LIVE_IP"; then
    echo "refusing: this is the live server"; exit 2
  fi
  case "$ENGINE" in *"$LIVE_IP"*|*addify.app*) echo "refusing: ENGINE points at live"; exit 2;; esac
  exec 9>/root/lab-lock
  if ! flock -n 9; then echo "$(date -u +%FT%TZ) lab busy, skipping tonight"; exit 0; fi
  if ! curl -fsS -m 6 "$ENGINE/health" >/dev/null; then
    echo "$(date -u +%FT%TZ) lab engine down at $ENGINE, skipping"; exit 0
  fi
  export PYTHONPATH="$REPO/engine:$REPO/engine/eval${PYTHONPATH:+:$PYTHONPATH}"
  export ADDIFY_ENGINE="$ENGINE"
  export CRATE_SHAZAM_PACE_N="${CRATE_SHAZAM_PACE_N:-5}"   # test-box pace (skill: null-hls-download)
  cd "$REPO/daily"
  python3 discover.py --take "$TAKE"
  rc=0; python3 run_batch.py --take "$TAKE" || rc=$?
  # run_batch: 0 ran, 2 engine down, 3 quarantined before the first clip
  echo "$(date -u +%FT%TZ) run_batch exit $rc"
  exit 0
  ;;
mac)
  HERE="$(cd "$(dirname "$0")" && pwd)"
  mkdir -p "$HERE/runs"
  newest="$(ssh -o ConnectTimeout=10 "$BOX" "ls -1t $REPO/daily/runs/*.jsonl 2>/dev/null | head -1" || true)"
  if [ -z "$newest" ]; then echo "no run on the box"; exit 0; fi
  local_copy="$HERE/runs/$(basename "$newest")"
  if [ -e "$local_copy.sent" ]; then echo "already sent $(basename "$newest")"; exit 0; fi
  scp -q "$BOX:$newest" "$local_copy"
  cd "$HERE"
  # ~/crate/daily finds ../eval; a repo checkout keeps evallib in ../engine/eval
  [ -d "$HERE/../engine/eval" ] && export PYTHONPATH="$HERE/../engine/eval${PYTHONPATH:+:$PYTHONPATH}"
  /usr/bin/python3 tg.py --send --top 5 --run "$local_copy" && touch "$local_copy.sent"
  ;;
*)
  echo "usage: $0 box|mac"; exit 64
  ;;
esac
