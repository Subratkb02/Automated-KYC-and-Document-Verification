#!/usr/bin/env bash
# Start Redis (if not already running), Celery worker + beat, and the web server in the background.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/run"
LOGS="$ROOT/logs"
VENV="$ROOT/.venv/bin"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
REDIS_PORT="${REDIS_PORT:-6379}"

[ -x "$VENV/python" ] || { echo "Run bin/setup.sh first." >&2; exit 1; }
mkdir -p "$RUN" "$LOGS"

running() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }

# Redis: reuse one that is already up (e.g. system service); otherwise start our own.
if redis-cli -p "$REDIS_PORT" ping >/dev/null 2>&1; then
    echo "Redis already running on port $REDIS_PORT"
else
    command -v redis-server >/dev/null || { echo "redis-server not installed." >&2; exit 1; }
    redis-server --port "$REDIS_PORT" --daemonize yes --dir "$RUN" \
        --pidfile "$RUN/redis.pid" --logfile "$LOGS/redis.log"
    echo "Started Redis on port $REDIS_PORT"
fi

cd "$ROOT/automated_kyc_verify"

if running "$RUN/celery-worker.pid"; then
    echo "Celery worker already running"
else
    "$VENV/celery" -A automated_kyc_verify worker -l info --detach \
        --pidfile="$RUN/celery-worker.pid" --logfile="$LOGS/celery-worker.log"
    echo "Started Celery worker"
fi

if running "$RUN/celery-beat.pid"; then
    echo "Celery beat already running"
else
    "$VENV/celery" -A automated_kyc_verify beat -l info --detach \
        --schedule="$RUN/celerybeat-schedule" \
        --pidfile="$RUN/celery-beat.pid" --logfile="$LOGS/celery-beat.log"
    echo "Started Celery beat"
fi

if running "$RUN/gunicorn.pid"; then
    echo "Web server already running"
else
    "$VENV/gunicorn" automated_kyc_verify.wsgi:application --bind "$HOST:$PORT" --workers 3 --daemon \
        --pid "$RUN/gunicorn.pid" \
        --access-logfile "$LOGS/web-access.log" --error-logfile "$LOGS/web-error.log"
    echo "Started web server"
fi

# Daemons write their PID files only after loading Django; wait so stop.sh can always find them.
failed=0
for svc in gunicorn:web-error celery-worker:celery-worker celery-beat:celery-beat; do
    pidfile="$RUN/${svc%%:*}.pid"
    for _ in $(seq 1 60); do
        running "$pidfile" && break
        sleep 0.5
    done
    if ! running "$pidfile"; then
        echo "${svc%%:*} failed to start; see $LOGS/${svc##*:}.log" >&2
        failed=1
    fi
done
[ "$failed" -eq 0 ] || exit 1

echo
echo "Portal: http://$HOST:$PORT/   (logs in $LOGS, stop with bin/stop.sh)"
