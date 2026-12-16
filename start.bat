@echo off
rem One-click start: backend + tunnel. Settings live in local.bat (not committed).
cd /d "%~dp0"
if not exist local.bat (
  echo Copy local.bat.example to local.bat and fill it in first.
  pause
  exit /b 1
)
call local.bat
start "clipper-server" cmd /k py -m uvicorn server.app:app --port 8787
if defined NGROK_DOMAIN (
  start "clipper-tunnel" cmd /k ngrok http --domain=%NGROK_DOMAIN% 127.0.0.1:8787
) else (
  start "clipper-tunnel" cmd /k cloudflared tunnel --url http://127.0.0.1:8787
)
