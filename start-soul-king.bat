@echo off
title Soul King Queue
cd /d "%~dp0"
if exist ".git" (
  echo Checking for Soul King updates...
  git pull --ff-only
  if errorlevel 1 echo Update check failed - starting with the current version.
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
)
".venv\Scripts\python.exe" bot.py
pause
