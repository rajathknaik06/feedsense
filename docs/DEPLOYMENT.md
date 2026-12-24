# Deployment

> **Verification status.** The Python and JavaScript code, tests, training, and the API/app were executed and pass. The `Dockerfile`, `docker-compose.yml` and GitHub Actions workflow follow standard patterns but were **not executed** (no Docker or GitHub runner was available); expect small first-run fixes. CI will exercise them.

## Local (development)
```bash
pip install -r requirements.txt
python -m feedsense          # SQLite file ./feedsense.db, API key empty = OPEN (development only)
```
## Docker Compose (reference deployment: app + PostgreSQL)
```bash
cp .env.example .env         # set POSTGRES_PASSWORD, FEEDSENSE_API_KEY, FEEDSENSE_SECRET, FEEDSENSE_BASE_URL
docker compose up --build -d
scripts/smoke_test.sh http://localhost:8000 "<FEEDSENSE_API_KEY>"
```
`FEEDSENSE_BASE_URL` is embedded in every printed QR code - set the final public https address **before** printing labels.

## Production notes
* **HTTPS is required** for the installable offline app (service workers only run on https or localhost). Put Caddy/nginx/a cloud load balancer in front.
* Use a managed PostgreSQL (or back up the `pgdata` volume: `docker compose exec db pg_dump -U feedsense feedsense > backup.sql`). Tables are created at start-up; there is no migration tool yet.
* Replace the shared API key with per-user authentication (OIDC) before wide rollout; add rate limiting on `/api/analyze*`.
* Model updates: re-train, run the tests, commit `models/`, bump `CACHE` in `web/sw.js`, redeploy; phones fetch the new models on their next online visit.
* Config summary: `DATABASE_URL`, `FEEDSENSE_API_KEY`, `FEEDSENSE_SECRET`, `FEEDSENSE_BASE_URL`, `FEEDSENSE_MAX_UPLOAD_MB`.

## CI/CD (`.github/workflows/ci.yml`)
`python` (3.11 + 3.12: ruff + 40 pytest tests) - `web` (16 Node tests) - `retrain` (re-trains from scratch into a scratch folder to prove the pipeline works) - `docker` (build, compose up, smoke test) - `publish` (tags `v*` -> image on GHCR).
