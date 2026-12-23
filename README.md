# Email Automation System

A multi-user web app for outreach by email: sign in with Google, import contacts
from a text file, write templates, and send campaigns from your own Gmail
account, with optional follow-ups and an estimate of who opened.

## Architecture

- `backend/`: FastAPI on PostgreSQL (SQLAlchemy, Alembic). Queues emails in the
  database, sends them through the Gmail API and serves the built frontend.
- `frontend/`: React (Vite, Tailwind, shadcn/ui).
- `tracker/`: a Cloudflare Worker that serves the open-tracking pixel and passes
  opens on to the app ([details](tracker/README.md)). Optional: without it the
  app serves the pixel itself.

Résumé attachments go to S3-compatible storage (such as Cloudflare R2), or to a
folder for local development.

## Run locally

Signing in needs your own Google OAuth client (web application) with the Gmail
API enabled and `http://localhost:8000/auth/callback` as a redirect URI.

### With Docker Compose

```sh
export GOOGLE_CLIENT_ID=...       # from the Google Cloud console
export GOOGLE_CLIENT_SECRET=...
docker compose up --build         # http://localhost:8000
```

### Without Docker

Needs Python 3.11 or later, Node 22 and PostgreSQL. In `backend/`:

```sh
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # then edit it; STORAGE_BACKEND=local needs no R2
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

In another shell, in `frontend/`:

```sh
npm ci
npm run dev                       # http://localhost:5173
```

`.env.example` sets `FRONTEND_URL` to the dev server and explains every setting.

## Tests

```sh
# backend/
ruff check .
pytest --ignore=tests/integration
# Integration tests need a throwaway PostgreSQL database whose name ends in _test.
TEST_DATABASE_URL=postgresql+asyncpg://postgres@localhost:5432/email_automation_test pytest tests/integration

# frontend/
npm run lint && npm run knip && npm run test:run

# tracker/
npm ci && npm run lint && npm test

# repository root, with pytest installed and Node 22
pytest deploy/tests
```

With Compose, `docker compose up -d db` provides both databases.

### End to end

Imports contacts, sends a campaign and records an open in a real browser, with a
local stand-in for Gmail and a local Worker. Nothing is sent. It needs the
backend and frontend dependencies above, Node 22, and a PostgreSQL database on
this machine (it refuses any other) that you don't mind it writing to.

```sh
(cd tracker && npm ci)
cd e2e
npm ci
npx playwright install chromium
DATABASE_URL=postgresql://postgres@localhost:5432/email_automation npm test
```

CI runs it against the Docker image (`E2E_APP_IMAGE`).

## Deploy

- [Google Cloud Run guide](deploy/gcp/README.md)
- [Moving from Render and Netlify](deploy/CUTOVER.md)

## What open tracking can and cannot tell you

An open means the image was fetched, so treat it as an estimate.

- Apple Mail and some scanners fetch images nobody looked at.
- Blocked images hide real opens.
- Viewing your own Sent copy can count.
- Gmail fetches images through its proxy, so the address and device are Google's.
- Opens right after sending are kept but not counted
  (`TRACKING_IGNORE_WINDOW_SECONDS`, longer for Gmail's proxy).
- A sent email keeps its pixel address for good.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
