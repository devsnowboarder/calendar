#!/bin/bash
set -e

# Directory where calendar.sh lives (works in both ~/PythonProject/calendar and Jenkins workspace)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_DIR="$HOME/PythonProject/calendar"

cd "$SCRIPT_DIR"

# 1. If running in a separate Jenkins workspace, sync ignored credentials/CSVs from local folder
if [ "$SCRIPT_DIR" != "$LOCAL_DIR" ] && [ -d "$LOCAL_DIR" ]; then
    cp -f "$LOCAL_DIR"/*.csv "$SCRIPT_DIR"/ 2>/dev/null || true
    [ -f "$LOCAL_DIR/credentials.json" ] && cp -f "$LOCAL_DIR/credentials.json" "$SCRIPT_DIR"/
    [ -f "$LOCAL_DIR/token.json" ] && cp -f "$LOCAL_DIR/token.json" "$SCRIPT_DIR"/
fi

# 2. Activate virtual environment (supports workspace .venv or parent ~/PythonProject/.venv)
if [ -d "$SCRIPT_DIR/.venv" ]; then
    source "$SCRIPT_DIR/.venv/bin/activate"
elif [ -d "$HOME/PythonProject/.venv" ]; then
    source "$HOME/PythonProject/.venv/bin/activate"
else
    python3 -m venv "$SCRIPT_DIR/.venv"
    source "$SCRIPT_DIR/.venv/bin/activate"
    pip install --upgrade pip
    pip install pymysql google-api-python-client google-auth-httplib2 google-auth-oauthlib
fi

echo "=========================================="
echo "1/2: Running mike_calendar_app.py"
echo "=========================================="
python3 mike_calendar_app.py


echo "=========================================="
echo "2/2: Running mike_calendar.py"
echo "=========================================="
python3 mike_calendar.py

echo "=== Calendar sync complete ==="