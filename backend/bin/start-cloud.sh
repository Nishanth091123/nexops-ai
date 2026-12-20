#!/bin/sh
# Start-up for single-instance cloud hosts (Render): prepare the database, then serve the API.
# Every step is safe to repeat on each restart or deploy.
set -eu
echo "1/4 Database migrations"
alembic upgrade head
echo "2/4 Reference data (roles, permissions, categories)"
python -m nexops.seed   # reference data only
if [ "${ALLOW_DEMO_DATA:-false}" = "true" ] && [ -n "${SEED_DEMO_PASSWORD:-}" ]; then
  # Portfolio demo: SYNTHETIC demo users, tickets and KB articles (created once, labelled).
  # A problem here (e.g. the demo password is rejected) is printed but never stops the API.
  python -m nexops.seed --demo || echo "DEMO DATA NOT CREATED: see the message above."
fi
echo "3/4 Owner account (only the first time)"
python -m nexops.owner --if-missing
echo "4/4 ML models (only the first time; restored from the database afterwards)"
python -m nexops.ml.train --if-missing
exec uvicorn nexops.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers \
  --forwarded-allow-ips '*' --workers 1
