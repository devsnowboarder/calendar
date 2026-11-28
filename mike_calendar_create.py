import csv
import os
import shlex
import subprocess
import time

SSH_CONFIG = {
    'ssh_host': os.environ.get('SSH_HOST', 'fastsnowboarder.com'),
    'ssh_port': int(os.environ.get('SSH_PORT', 22)),
    'ssh_username': os.environ.get('SSH_USER', 'fastsnow'),
}

DB_CONFIG = {
    'user': os.environ.get('DB_USER', 'fastsnow_activities'),
    'password': os.environ.get('DB_PASS', 'password123123'),
    'database': os.environ.get('DB_NAME', 'fastsnow_activities'),
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXPORT_CSV_PATH = os.path.join(BASE_DIR, 'events.csv')

SETUP_AND_SEED_SQL = """
USE fastsnow_activities;

DROP TABLE IF EXISTS activities;

CREATE TABLE activities (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    summary VARCHAR(255) NOT NULL,
    location VARCHAR(255) DEFAULT NULL,
    description TEXT DEFAULT NULL,
    start_datetime DATETIME NOT NULL,
    end_datetime DATETIME NOT NULL,
    timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    INDEX idx_start_datetime (start_datetime),
    INDEX idx_end_datetime (end_datetime)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO activities (
    summary,
    location,
    description,
    start_datetime,
    end_datetime,
    timezone
) VALUES
    (
        'Vasona Lake',
        'Los Gatos, CA',
        'Xmas Walk in the park.',
        '2026-12-05 17:00:00',
        '2026-12-05 19:00:00',
        'America/Los_Angeles'
    ),
    (
        'Vasona Lake',
        'Los Gatos, CA',
        'Xmas Walk in the park.',
        '2026-12-06 17:00:00',
        '2026-12-06 19:00:00',
        'America/Los_Angeles'
    );

SELECT
    summary,
    location,
    description,
    DATE_FORMAT(start_datetime, '%Y-%m-%dT%H:%i:%s') AS start_datetime,
    DATE_FORMAT(end_datetime, '%Y-%m-%dT%H:%i:%s') AS end_datetime,
    timezone
FROM activities
ORDER BY start_datetime ASC;
"""

SELECT_SQL = """
USE fastsnow_activities;

SELECT
    summary,
    location,
    description,
    DATE_FORMAT(start_datetime, '%Y-%m-%dT%H:%i:%s') AS start_datetime,
    DATE_FORMAT(end_datetime, '%Y-%m-%dT%H:%i:%s') AS end_datetime,
    timezone
FROM activities
ORDER BY start_datetime ASC;
"""


def run_remote_sql(sql_script, output_mode="default", retries=3, retry_delay=3):
    """Pipes SQL over SSH to the remote mysql CLI with automatic retry for SSH throttling."""
    ssh_target = f"{SSH_CONFIG['ssh_username']}@{SSH_CONFIG['ssh_host']}"

    if output_mode == "table":
        format_flag = "--table "
    elif output_mode == "batch":
        format_flag = "--batch "
    else:
        format_flag = ""

    remote_cmd = (
        f"MYSQL_PWD={shlex.quote(DB_CONFIG['password'])} "
        f"mysql {format_flag}--default-character-set=utf8mb4 "
        f"-u {shlex.quote(DB_CONFIG['user'])} {shlex.quote(DB_CONFIG['database'])}"
    )
    ssh_cmd = [
        'ssh',
        '-o', 'ConnectTimeout=10',
        '-p', str(SSH_CONFIG['ssh_port']),
        ssh_target,
        remote_cmd,
    ]

    for attempt in range(1, retries + 1):
        result = subprocess.run(
            ssh_cmd,
            input=sql_script,
            text=True,
            capture_output=True,
        )
        if result.returncode == 0:
            return result.stdout

        err_msg = result.stderr.strip()
        if result.returncode == 255 and attempt < retries:
            print(f"SSH connection closed (attempt {attempt}/{retries}). Retrying in {retry_delay}s...")
            time.sleep(retry_delay)
            continue

        raise RuntimeError(f"Remote MySQL command failed (exit {result.returncode}): {err_msg}")


def setup_seed_and_preview(sql_script=SETUP_AND_SEED_SQL):
    """Rebuilds table, inserts seed data, and prints the resulting table in one SSH session."""
    output = run_remote_sql(sql_script, output_mode="table")
    print("Recreated 'activities' table and inserted rows successfully.")
    if output.strip():
        print("\nCurrent rows in 'activities':")
        print(output)


def export_activities_to_csv(output_path=EXPORT_CSV_PATH, sql_script=SELECT_SQL):
    """Queries the activities table in tab-separated batch mode and writes a standard CSV file."""
    raw_tsv = run_remote_sql(sql_script, output_mode="batch")
    lines = [line for line in raw_tsv.splitlines() if line.strip()]

    if not lines:
        print("No rows returned to export.")
        return

    rows = []
    for line in lines:
        cols = [
            "" if val == r"\N" else val
            for val in line.split("\t")
        ]
        rows.append(cols)

    with open(output_path, mode='w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, quoting=csv.QUOTE_MINIMAL)
        writer.writerows(rows)

    print(f"Exported {len(rows) - 1} row(s) to '{output_path}'.")


if __name__ == '__main__':
    setup_seed_and_preview()
    time.sleep(2)
    export_activities_to_csv()