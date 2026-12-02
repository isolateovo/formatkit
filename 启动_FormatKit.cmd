@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "FormatKit.exe" (
  start "" "FormatKit.exe"
  exit /b 0
)
py -3.12 run.py
if errorlevel 1 (
  echo.
  echo FormatKit failed to start. Python 3.12 is required when running from source.
  pause
)