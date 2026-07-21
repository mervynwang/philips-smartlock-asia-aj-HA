#!/bin/sh
pkill -f listen_lock.py 2>/dev/null
sleep 1
. /share/lock/.env
export LOCK_KEY
/share/lock/venv/bin/python3 -u /share/lock/listen_lock.py \
  --device HX12232110647 \
  >> /share/lock/lock_bt.log 2>&1 &
echo $! > /share/lock/lock.pid
