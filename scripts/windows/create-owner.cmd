@echo off
rem Creates (or resets the password of) the Owner account: full access to PraganyaDesk AI.
rem It asks for the email, name and password. The password is typed hidden and stored only as
rem an Argon2id hash in your local database. Nothing is written into the project files.
rem Run start-db.cmd first. Run this again any time to reset the Owner password.
rem Optional: set OWNER_EMAIL / OWNER_NAME before running to skip those questions.
cd /d "%~dp0..\..\backend"
set DATABASE_URL=postgresql+psycopg://nexops:nexops@127.0.0.1:5432/nexops
set REDIS_URL=redis://127.0.0.1:6379/0
set MLFLOW_TRACKING_URI=off
uv run alembic upgrade head || goto :error
uv run python -m nexops.owner || goto :error
goto :eof
:error
echo Owner setup failed. Is Docker Desktop running? Try scripts\windows\start-db.cmd
exit /b 1
