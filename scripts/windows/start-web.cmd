@echo off
rem Starts the web app on http://localhost:5173 (it forwards /api to the API on 127.0.0.1:8000).
cd /d "%~dp0..\..\frontend"
if not exist node_modules call npm install
npm run dev
