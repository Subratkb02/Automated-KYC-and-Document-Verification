# EcoMonitor

EcoMonitor is a Django REST application with JWT auth, Celery background tasks, and a Redis-backed schedule for cleanup jobs.

## Local setup

1. Create and activate a virtual environment.

```bash
cd /home/subrat-kumar-behera/Documents/Projects/EcoMonitor
python -m venv .venv
source .venv/bin/activate
```

2. Install dependencies.

```bash
pip install -r requirements.txt
```

3. Configure environment variables.

Copy the template and edit the values if needed:

```bash
cd /home/subrat-kumar-behera/Documents/Projects/EcoMonitor
cp .env.example .env
```

The project loads `.env` automatically from either the repo root or the Django project directory.

4. Run migrations.

```bash
cd /home/subrat-kumar-behera/Documents/Projects/EcoMonitor/ecomonitor
python manage.py migrate
```

5. Create an admin user if you need the Django admin.

```bash
python manage.py createsuperuser
```

6. Start Redis, then run the web app.

```bash
redis-server
python manage.py runserver
```

7. In a second terminal, start Celery worker and beat if you want background jobs.

```bash
celery -A ecomonitor worker -l info
celery -A ecomonitor beat -l info
```

## Tests

```bash
python manage.py test
```

## GitHub push checklist

- Keep `.env`, `db.sqlite3`, `celerybeat-schedule`, `dump.rdb`, and `.venv/` out of git.
- Commit `.env.example` and the code changes only.
- If this folder is not yet a git repo, initialize it with `git init`, add your remote, then push.
