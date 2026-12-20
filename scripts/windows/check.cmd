@echo off
rem Quick health check of the local stack. Each line should say HTTP 200 in well under 1 second.
cd /d "%~dp0..\.."
echo --- Docker containers
docker compose ps postgres redis
echo --- API (direct)
curl.exe -s -o NUL -w "API direct:  HTTP %%{http_code} in %%{time_total}s\n" http://127.0.0.1:8000/api/v1/health/ready
curl.exe -s http://127.0.0.1:8000/api/v1/health/ready
echo.
echo --- API through the web app
curl.exe -s -o NUL -w "Through web: HTTP %%{http_code} in %%{time_total}s\n" http://localhost:5173/api/v1/health/ready
echo --- Newest 5 tickets in the database
docker compose exec -T postgres psql -U nexops -d nexops -c "select number, title, status, created_at from tickets order by created_at desc limit 5"
