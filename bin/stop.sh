#!/usr/bin/env bash
# Stop everything bin/start.sh launched. A Redis that was already running (e.g. system service) is left alone.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/run"

stop() {
    local name="$1" pidfile="$RUN/$2"
    if [ ! -f "$pidfile" ]; then
        echo "$name: not running"
        return
    fi
    local pid
    pid="$(cat "$pidfile")"
    if kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid"
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.5
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -KILL "$pid"
            echo "$name: force-killed"
        else
            echo "$name: stopped"
        fi
    else
        echo "$name: not running (stale pid file)"
    fi
    rm -f "$pidfile"
}

stop "Web server"    gunicorn.pid
stop "Celery beat"   celery-beat.pid
stop "Celery worker" celery-worker.pid
stop "Redis"         redis.pid
