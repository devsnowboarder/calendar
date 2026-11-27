cat << 'EOF' > ~/PythonProject/calendar/calendar.sh
#!/bin/bash
set -euo pipefail

cd "${WORKSPACE:-$(pwd)}"

echo "=========================================="
echo "1. Syncing local credentials, token & CSV"
echo "=========================================="
cp -f ~/PythonProject/calendar/credentials.json \
      ~/PythonProject/calendar/token.json \
      ~/PythonProject/calendar/events.csv .

echo "=========================================="
echo "2. Running mike_calendar.py"
echo "=========================================="
~/PythonProject/.venv/bin/python mike_calendar.py

cp -f token.json ~/PythonProject/calendar/token.json

echo "Done!"
EOF
chmod +x ~/PythonProject/calendar/calendar.sh