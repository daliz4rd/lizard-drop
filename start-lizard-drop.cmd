@echo off
rem Double-click to start the Lizard Drop receiver. Close this window to stop it.
title Lizard Drop receiver
cd /d "%~dp0"
uv run uvicorn app.main:app --host 0.0.0.0 --port 8765 --timeout-graceful-shutdown 3
rem Keep the window open if the receiver stops, so any error message can be read
pause
