#!/bin/bash
# play-1218 five-clip gate on the TEST BOX (165.22.231.221), base 31701e0 (hiker-1217) vs play-1218.
# Same shape as crown-ebro's ebro-gate.sh (the acc-1217 gate): two labs, one scan at a time, ABAB
# (r1 base first, r2 new first), ebro through the replay phone (ebro_flow.py), the rest through
# kit/tests/appflow.py. Needs /root/lab-lock held by "play-1218". Kills only PIDs in its pid files.
# From the Mac (trees by git archive, no clone on the box):
#   for L in base:31701e0 new:<play-1218 sha>; do n=${L%%:*}; sha=${L#*:}; git -C ~/crate-play1218 archive $sha engine | \
#     ssh -i ~/.ssh/addify_server root@165.22.231.221 "rm -rf /opt/addify/lab-play-$n/src && mkdir -p /opt/addify/lab-play-$n/src && \
#     tar x -C /opt/addify/lab-play-$n/src && ln -sfn /opt/addify/lab-play-$n/src/engine /opt/addify/lab-play-$n/engine"; done
#   scp -i ~/.ssh/addify_server ~/addify-harness/play1218/play-gate.sh root@165.22.231.221:/opt/addify/play-gate.sh
#   ssh -i ~/.ssh/addify_server root@165.22.231.221 'echo play-1218 > /root/lab-lock; bash /opt/addify/play-gate.sh setup && \
#     nohup bash /opt/addify/play-gate.sh run > /opt/addify/play-gate/run.log 2>&1 &'
set -u
grep -q play-1218 /root/lab-lock 2>/dev/null || { echo "lab-lock is not ours, stopping"; exit 1; }
V=/opt/addify/venvs/2abee7bd6854edfb-ytdlp2026.12.12/bin/python
G=/opt/addify/play-gate; mkdir -p $G
setup() {   # the ebro replay phone beside the gate (the engine trees come from the Mac, see above)
  for n in base new; do echo "$n: $(ls /opt/addify/lab-play-$n/engine/server.py)"; done
  cp /opt/addify/ebro-gate/ebro_flow.py /opt/addify/ebro-gate/ebro-phone-table.json $G/ 2>/dev/null \
    || echo "copy ebro_flow.py + ebro-phone-table.json from ~/addify-harness/crown-ebro to $G"
}
stop() { L=/opt/addify/$1; P=$(cat $L/pid 2>/dev/null)
  if [ -n "$P" ] && readlink /proc/$P/cwd 2>/dev/null | grep -q "$L/"; then kill $P; for i in $(seq 1 30); do kill -0 $P 2>/dev/null || break; sleep 1; done; fi; }
start() { L=/opt/addify/$1; mkdir -p $L/data $L/cache $L/tmp $L/xdg
  ( set -a; . /etc/addify/engine.env; . /etc/addify/engine.local.env 2>/dev/null; set +a
    export PORT=$2 BIND=127.0.0.1 CRATE_TIMING=$L/tlog.jsonl CRATE_DATA_DIR=$L/data CRATE_PERSIST_DIR=$L/cache \
      ADDIFY_CORRECTIONS=$L/data/corrections.json ADDIFY_FIXQUEUE=$L/data/fixqueue.jsonl TMPDIR=$L/tmp XDG_CACHE_HOME=$L/xdg
    export ADDIFY_SCAN_SLOTS=3 ADDIFY_SCAN_QUEUE_WAIT_S=60 CRATE_SHAZAM_PACE_MAX_WAIT_S=60 CRATE_PHONE_ANSWER=7 CRATE_PHONE_MAX_MISSES=3 CRATE_PHONE_FETCH=1 CRATE_SHAZAM_PACE_N=5
    unset ADDIFY_X_ALERT_ENV ADDIFY_TMP_SWEEP
    [ "$1" = lab-play-new ] && export CRATE_RESPED_LEAD=on   # play-1218: the display rule on in the branch lab; CRATE_IG_PAID_HINTS stays off (no paid reads)
    cd $L/engine; exec nohup $V -u server.py > $L/engine.log 2>&1 ) &
  for i in $(seq 1 90); do curl -s -m 2 127.0.0.1:$2/health >/dev/null && break; sleep 2; done
  P=$(ss -ltnp | grep "127.0.0.1:$2 " | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2); echo $P > $L/pid
  echo "started $1 :$2 pid $P $(ps -o lstart= -p $P) $(readlink /proc/$P/cwd)"; }
run() {
  stop lab-play-base; stop lab-play-new; start lab-play-base 8791; start lab-play-new 8792
  declare -A U=([kelthraxx]=https://vt.tiktok.com/ZSXWjGrqT/ [kyks]=https://www.tiktok.com/@kyks.edits7/video/7648736728290790688 \
    [mason]=https://www.tiktok.com/@masonxantal/video/7667314969716772117 [bouch]=https://www.tiktok.com/@bouch.szn/video/7651437319941066005 \
    [ebro]=https://vt.tiktok.com/ZSGu8G6fu/)
  lane() { [ $1 = 8792 ] && echo new || echo base; }
  dir() { [ $1 = 8792 ] && echo lab-play-new || echo lab-play-base; }
  for r in ${ROUNDS:-1 2}; do
    for c in ${CLIPS:-ebro kelthraxx kyks mason bouch}; do
      if [ $r = 1 ]; then order="8791 8792"; else order="8792 8791"; fi
      for p in $order; do
        echo "== r$r $c $(lane $p) $(date -u +%H:%M:%S)"
        if [ $c = ebro ]; then
          timeout 480 $V $G/ebro_flow.py --base http://127.0.0.1:$p --out $G/r${r}_${c}_$(lane $p).jsonl \
            --tlog /opt/addify/$(dir $p)/tlog.jsonl --table $G/ebro-phone-table.json --engine /opt/addify/$(dir $p)/engine \
            $c=${U[$c]} 2>&1 | tail -1
        else
          timeout 420 python3 /opt/addify/kit/tests/appflow.py --base http://127.0.0.1:$p --out $G/r${r}_${c}_$(lane $p).jsonl \
            --tlog /opt/addify/$(dir $p)/tlog.jsonl --conc 1 --nocache 1 $c=${U[$c]} 2>&1 | head -1
        fi
        sleep 20
      done
    done
  done
  stop lab-play-base; stop lab-play-new; echo GATE_DONE $(date -u +%H:%M:%S)
}
case "${1:-}" in setup) setup;; run) run;; stop) stop lab-play-base; stop lab-play-new;; *) echo "usage: setup | run | stop";; esac
