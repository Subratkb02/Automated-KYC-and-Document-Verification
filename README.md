# Automated KYC Verify — Aadhaar KYC Verification Portal

Upload an Aadhaar document, verify it online against UIDAI via an OTP sent to the holder's linked mobile, and see the result in the dashboard. Built on Django REST, JWT auth, and Celery + Redis.

## Quick start

```bash
bin/setup.sh    # virtualenv, dependencies, .env, migrations (SQLite)
bin/start.sh    # Redis (if not running), Celery worker + beat, gunicorn on http://127.0.0.1:8000
bin/stop.sh     # stops what start.sh launched
```

`HOST`, `PORT` and `REDIS_PORT` can be overridden, e.g. `PORT=9000 bin/start.sh`. Logs go to `logs/`, PID files to `run/`.

Requires Python 3.12+ and `redis-server` (`sudo apt install redis-server`).

## Verification flow

1. Sign up or sign in on the portal.
2. Enter your full name as printed on Aadhaar, the 12-digit Aadhaar number, and upload the document (PDF/JPG/PNG, max 5 MB).
   The number is checked locally (Verhoeff checksum) before any paid API call.
3. The provider asks UIDAI to send an OTP to the Aadhaar-linked mobile. Enter it.
4. A Celery worker exchanges the OTP for the UIDAI profile and compares names (≥ 85 % similarity).
   The result shows **VERIFIED** or **NOT VERIFIED** with the reason.

Only the last 4 Aadhaar digits are stored. Uploaded documents go to `media/`, which is never served over HTTP.

API:

| Endpoint | Body |
|---|---|
| `POST /api/kyc/aadhaar/start/` (multipart) | `full_name`, `aadhaar_number`, `document` |
| `POST /api/kyc/aadhaar/verify-otp/` | `task_id`, `otp` |
| `GET /api/tasks/status/?ids=<task_id>` | poll the result |

## Verification providers

Set in `.env`:

- `KYC_PROVIDER=mock` (default): offline. Any checksum-valid number (e.g. `2345 6789 0124`) works, the OTP is `123456`, and the holder name is `Test User`.
- `KYC_PROVIDER=surepass`: real verification via [Surepass](https://surepass.io). Set `SUREPASS_API_TOKEN`, and `SUREPASS_BASE_URL` to the sandbox or production host from your Surepass dashboard. Endpoint paths are configurable (`SUREPASS_GENERATE_OTP_PATH`, `SUREPASS_SUBMIT_OTP_PATH`) in case your plan uses different ones.

To add another provider (Sandbox.co.in, Setu, Cashfree…), implement `request_otp` / `verify_otp` in `automated_kyc_verify/hub/kyc_providers.py` and register it in `get_aadhaar_provider()`.

## Admin

```bash
cd automated_kyc_verify && ../.venv/bin/python manage.py createsuperuser
```

Admin is at `/admin/`. Under gunicorn its CSS isn't served; use `python manage.py runserver` for a styled admin during development.

## Tests

```bash
cd automated_kyc_verify && ../.venv/bin/python manage.py test
```

## Git hygiene

Keep `.env`, `db.sqlite3`, `media/`, `run/`, `logs/` and `.venv/` out of git (already in `.gitignore`).
