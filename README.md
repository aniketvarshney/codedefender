# CodeDefender

Evidence-grounded AI technical interview coach that analyzes GitHub repositories,
generates adaptive questions, evaluates answers and produces personalized study
plans.

## Local deployment

Prerequisites: Docker with Compose and a Groq API key.

1. Copy `.env.example` to `.env` if one does not already exist.
2. Set `GROQ_API_KEY` and generate a unique `AUTH_SECRET_KEY` with
   `python3 -c "import secrets; print(secrets.token_hex(32))"`.
   Optionally set `GITHUB_TOKEN` for GitHub API access.
3. Run `docker compose up --build -d`.

Compose starts PostgreSQL, applies Alembic migrations before starting the
FastAPI backend, and serves the React frontend once the API is ready.

- UI: http://localhost:8501
- API documentation: http://localhost:8000/docs
- Readiness: http://localhost:8000/health/ready

Use `docker compose ps` to check service status and
`docker compose logs -f app ui` to troubleshoot.
Stop services with `docker compose down`; the named PostgreSQL volume persists.

This Compose configuration is for local development. Before public deployment,
use managed secrets, a protected database, HTTPS, and production configuration.

## Private staging

Use a dedicated PostgreSQL database reachable from the staging host. Store
staging credentials outside the checkout and set these values in the staging
environment file:

- `DATABASE_URL` with the PostgreSQL driver and TLS settings required by your database
- `AUTH_SECRET_KEY` with a fresh random secret
- `GROQ_API_KEY` and, optionally, `GITHUB_TOKEN`

Check that `DATABASE_URL` points to staging before startup. The API runs
Alembic migrations against that database.

```sh
STAGING_ENV_FILE=/path/to/staging.env docker compose -f compose.staging.yaml up --build --wait
```

The API is reachable only within the Compose network and the UI listens on the
host loopback at port 8502 by default. Use an SSH tunnel for private testing,
or put an access-controlled HTTPS reverse proxy in front of the UI.
The UI forwards its API requests to FastAPI over the Compose network.

Verify sign-in, interview refresh, all five answers, and report viewing and
refresh in Chrome using a staging account before promoting a release.

## Frontend on Render

To connect the React frontend to an existing Render API, create a Docker web
service from this repository with branch `main`, root directory `ui`,
Dockerfile path `./Dockerfile`, and health check path `/`. Set
`CODEDEFENDER_API_URL` to the backend's HTTPS URL followed by `/api/v1`
without a trailing slash. The frontend listens on Render's `PORT` and
forwards API requests to the existing backend.

## Tests

With Python 3.12 and a configured virtual environment:

```sh
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

## Frontend development

With Node.js 22.12 or later and FastAPI running on port 8000:

```sh
npm --prefix ui ci
npm --prefix ui run dev
```

Open http://localhost:8501. Set `CODEDEFENDER_API_URL` when starting the dev
server to use a different FastAPI base URL. It defaults to
`http://127.0.0.1:8000/api/v1`. Build the static frontend with
`npm --prefix ui run build`.
