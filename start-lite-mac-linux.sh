#!/usr/bin/env bash
# Lite mode: no Whisper, no OCR, no Ollama, no face model, no video scanning on this PC.
cd "$(dirname "$0")"
export AVENGER_LITE=1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up Python environment (light components only)..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
fi
if ! cmp -s server/requirements.txt .venv/installed-requirements.txt; then
  .venv/bin/pip install -r server/requirements.txt && cp server/requirements.txt .venv/installed-requirements.txt
fi
( sleep 2; (command -v open >/dev/null && open http://localhost:8765) || xdg-open http://localhost:8765 ) >/dev/null 2>&1 &
.venv/bin/python server/app.py
