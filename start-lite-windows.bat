@echo off
title Adlevelify Avenger 1 - LITE (outside AI, low-spec PCs)
cd /d "%~dp0"
rem Lite mode: no Whisper, no OCR, no Ollama, no face model, no video scanning on this PC.
rem Your own Gemini / ChatGPT / Claude does the analysis through copy-paste prompts.
set AVENGER_LITE=1
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up Python environment - small, light components only...
  py -3 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r server\requirements.txt
)
fc /b server\requirements.txt .venv\installed-requirements.txt >nul 2>&1 || (
  echo Installing new components...
  ".venv\Scripts\python.exe" -m pip install -r server\requirements.txt && copy /y server\requirements.txt .venv\installed-requirements.txt >nul
)
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 4; Start-Process http://localhost:8765"
".venv\Scripts\python.exe" server\app.py
pause
