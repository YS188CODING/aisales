#!/usr/bin/env bash
# One command to run the AISales demo: bash start.sh
set -e
cd "$(dirname "$0")"
echo "== Installing (first time only, about 1 minute) =="
python3 -m pip install -q -r requirements.txt
if [ ! -f aisales.db ]; then
  echo "== Creating the demo company =="
  python3 -m scripts.seed_demo --reset
fi
echo
echo "== AISales is starting =="
echo "In Codespaces: click 'Open in Browser' in the pop-up at the bottom right,"
echo "or open the PORTS tab next to TERMINAL and click the globe icon on port 8000."
echo "Log in as anna@demo.com / demo1234. Press Ctrl+C here to stop."
echo
DEMO_MODE=true python3 -m uvicorn aisales.main:app --host 0.0.0.0 --port 8000
