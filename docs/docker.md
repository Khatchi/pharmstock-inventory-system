# Running PharmStock with Docker Compose

## Prerequisites

1. Create `backend/.env` from `backend/.env.example`:

   ```bash
   cp backend/.env.example backend/.env
   ```

2. Update `backend/.env` with a strong `SECRET_KEY` and matching database values (`DB_NAME`, `DB_USER`, `DB_PASSWORD`). For local HTTP testing with Docker Compose, keep `DEBUG=True` (or set `SECURE_SSL_REDIRECT=False` if testing over HTTP with `DEBUG=False`).

## Start the Stack

Pass `--env-file backend/.env` so both `db` and `backend` receive your database credentials:

```bash
docker compose --env-file backend/.env up --build -d
```

On startup, `entrypoint.sh` waits until PostgreSQL passes its healthcheck, runs `python manage.py migrate --noinput`, and starts `gunicorn` on port `8000`.

Verify the service is healthy:

```bash
curl http://localhost:8000/health/
```

## Create a Superuser

```bash
docker compose --env-file backend/.env exec backend python manage.py createsuperuser
```

## Run the Test Suite

*(Requires `ALTER USER <DB_USER> CREATEDB;` or a `DB_USER` with permission to create `test_*` databases; the default `postgres_user` / `DB_USER` in `postgres:16-alpine` is a PostgreSQL superuser.)*

```bash
docker compose --env-file backend/.env exec backend python manage.py test -v 2 --noinput
```

## Stop the Stack

```bash
docker compose --env-file backend/.env down
# Add -v to also remove postgres_data and media_data volumes:
# docker compose --env-file backend/.env down -v
```
