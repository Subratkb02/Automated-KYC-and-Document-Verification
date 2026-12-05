#!/usr/bin/env bash
# One-time setup: virtualenv, dependencies, .env, database migrations.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v python3 >/dev/null || { echo "python3 is required." >&2; exit 1; }
command -v redis-server >/dev/null || echo "WARNING: redis-server not found. Install it (e.g. 'sudo apt install redis-server') before running bin/start.sh." >&2

if [ ! -d .venv ]; then
    echo "==> Creating virtualenv in .venv"
    python3 -m venv .venv
fi

echo "==> Installing dependencies"
.venv/bin/pip install -r requirements.txt -q

if [ ! -f .env ]; then
    echo "==> Creating .env from .env.example"
    secret="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
    sed "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=${secret}|" .env.example > .env
fi

mkdir -p run logs media

echo "==> Running migrations"
(cd automated_kyc_verify && ../.venv/bin/python manage.py migrate --noinput)

cat <<EOF

Setup complete.
  - Create an admin user:  (cd automated_kyc_verify && ../.venv/bin/python manage.py createsuperuser)
  - Online verification:   set KYC_PROVIDER=surepass and SUREPASS_API_TOKEN in .env
                           (default is the offline mock: OTP 123456, name "Test User")
  - Start the portal:      bin/start.sh
EOF
