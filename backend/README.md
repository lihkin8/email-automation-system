# Backend

FastAPI app, PostgreSQL, Alembic migrations. Setup, running and tests are in the
[root README](../README.md); every setting is described in
[.env.example](.env.example).

- Entry point: `app/main.py`. The server as the container starts it:
  `python -m app.serve` (port `PORT`, default 8080).
- Routes: `app/routers/`. The JSON API is under `/api`; `/auth`, `/track`,
  `/internal` and `/health` are at the root.
- Sending: `app/services/outbox.py` (queue), `app/services/jobs/` (inline or
  Cloud Tasks) and `app/services/email_service.py` (Gmail).
- Migrations are never run by the app: `alembic upgrade head`.
