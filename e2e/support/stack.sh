#!/usr/bin/env bash
# Starts the API for the end-to-end suite on a dedicated, freshly built database.
#
# Every run: drop and recreate $E2E_DB, migrate, seed the labelled synthetic demo data, train the
# ML models into var/e2e-models, then serve the API. Uses the scripted test-double LLM
# (support/fake_llm.py) so no API key is needed; canned replies say nothing about model quality.
set -euo pipefail
cd "$(dirname "$0")/../../backend"

export E2E_DB="${E2E_DB:-nexops_e2e}"
PG_BASE="${E2E_PG_URL:-postgresql+psycopg://nexops:nexops@localhost:5432}"
export DATABASE_URL="$PG_BASE/$E2E_DB"
export REDIS_URL="${E2E_REDIS_URL:-redis://localhost:6379/14}"
export SEED_DEMO_PASSWORD="${DEMO_PASSWORD:?Set DEMO_PASSWORD}"
export MODEL_DIR="./var/e2e-models"
export STORAGE_DIR="./var/e2e-storage"
export DEV_MAILBOX_DIR="${DEV_MAILBOX_DIR:-./var/e2e-mailbox}"
export MLFLOW_TRACKING_URI=off
export JOBS_EAGER=true
export GEMINI_API_KEY=
export FALLBACK_LLM_BASE_URL="http://127.0.0.1:${FAKE_LLM_PORT:-9900}"
export FALLBACK_LLM_MODEL=scripted-test-double
export FRONTEND_URL="${BASE_URL:-http://localhost:5180}"
export CORS_ORIGINS="[\"$FRONTEND_URL\"]"
# Many browser sign-ins (and the ZAP scanner's thousands of requests) come from one IP in a few
# minutes, so this disposable stack raises the limits; production keeps the defaults, and the
# limits themselves are covered by the backend security tests.
export LOGIN_RATE_PER_IP=1000
export LOGIN_RATE_PER_EMAIL=500
export API_RATE_PER_MINUTE_IP=200000
export API_RATE_PER_MINUTE_USER=200000

uv run python - <<'PY'
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
import redis

url = make_url(os.environ["DATABASE_URL"])
assert url.database and url.database.endswith("_e2e"), "refusing to reset a non-e2e database"
admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
with admin.connect() as conn:
    conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
    conn.execute(text(f'CREATE DATABASE "{url.database}"'))
redis.Redis.from_url(os.environ["REDIS_URL"]).flushdb()
PY
rm -rf "$MODEL_DIR" "$STORAGE_DIR" "$DEV_MAILBOX_DIR"
uv run alembic upgrade head
uv run python -m nexops.seed --demo
uv run --extra ml python -m nexops.ml.train --report "$MODEL_DIR/report.md" >/dev/null
uv run --extra ml python -c "from nexops.worker.tasks import score_sla; score_sla()"
exec uv run --extra ml uvicorn nexops.main:app --host 127.0.0.1 --port "${API_PORT:-8100}"
