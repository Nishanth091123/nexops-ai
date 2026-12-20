@echo off
rem Starts PostgreSQL (pgvector) and Redis in Docker Desktop. Run from anywhere.
cd /d "%~dp0..\.."
docker compose up -d postgres redis
docker compose ps postgres redis
