@echo off
rem Starts the API on http://127.0.0.1:8000 for local development on Windows.
rem 127.0.0.1 (not localhost): Docker publishes the databases on IPv4 only, and on Windows every
rem refused IPv6 attempt for "localhost" costs about 2 seconds per new connection.
rem JOBS_EAGER=true runs background jobs (AI triage, document indexing, SLA scoring) inside the
rem API, so no Celery worker is needed. Values set here win over backend\.env.
cd /d "%~dp0..\..\backend"
set DATABASE_URL=postgresql+psycopg://nexops:nexops@127.0.0.1:5432/nexops
set REDIS_URL=redis://127.0.0.1:6379/0
set JOBS_EAGER=true
set MLFLOW_TRACKING_URI=off
uv run alembic upgrade head || goto :error
rem Sync roles, permissions and reference data (safe to repeat; never touches your tickets).
uv run python -m nexops.seed || goto :error
rem Train the ticket classifier once (used to auto-route new tickets to the right team; no API key).
uv run python -m nexops.ml.train --if-missing || goto :error
uv run uvicorn nexops.main:app --reload --reload-dir src --host 127.0.0.1 --port 8000
goto :eof
:error
echo Database migration failed. Is Docker Desktop running? Try scripts\windows\start-db.cmd
exit /b 1
