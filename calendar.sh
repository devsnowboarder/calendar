#!/bin/bash
set -e

SRC_DIR="$HOME/PythonProject/calendar"

# Copy CSVs and Google OAuth credentials from local project folder into Jenkins workspace
cp -f "$SRC_DIR"/*.csv . 2>/dev/null || true
cp -f "$SRC_DIR/credentials.json" . 2>/dev/null || true
cp -f "$SRC_DIR/token.json" . 2>/dev/null || true

echo "=========================================="
echo "Running mike_calendar.py"
echo "=========================================="
"$SRC_DIR/.venv/bin/python" mike_calendar.py