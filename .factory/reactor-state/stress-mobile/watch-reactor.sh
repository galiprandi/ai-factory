#!/usr/bin/env bash
set -u
cd /home/galiprandi/orca/workspaces/ai-factory/penguin
pidfile=/tmp/ai-factory-reactor.pid
log=.factory/reactor-state/stress-mobile/reactor.log
while true; do
  pid=""
  [ -f "$pidfile" ] && pid=$(cat "$pidfile" 2>/dev/null || true)
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    echo "{\"event\":\"operator-watch-restarting-reactor\",\"time_unix\":$(date +%s)}" >> "$log"
    AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/reactor_cli.py run \
      --topic ai-factory.events.v1 \
      --group-id ai-factory-reactor-stress-mobile \
      >> "$log" 2>&1 &
    echo $! > "$pidfile"
  fi
  sleep 10
done
