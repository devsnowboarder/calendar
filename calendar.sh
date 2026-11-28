#!/bin/bash
set -euo pipefail

cd "${WORKSPACE:-$(pwd)}"

echo "=========================================="
echo "Running mike_calendar.py"
echo "=========================================="
~/PythonProject/.venv/bin/python mike_calendar.py

echo "Done!"