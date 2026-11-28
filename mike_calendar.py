import argparse
import csv
import glob
import hashlib
import os
import time
from datetime import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


SCOPES = ['https://www.googleapis.com/auth/calendar']
BATCH_SIZE = 20

# Resolve all paths relative to the directory where this script lives
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_PATH = os.path.join(BASE_DIR, 'credentials.json')
TOKEN_PATH = os.path.join(BASE_DIR, 'token.json')
ERROR_LOG_FILE = 'errors.csv'
ERROR_LOG_PATH = os.path.join(BASE_DIR, ERROR_LOG_FILE)


def parse_time_field(time_str, timezone):
    """Detects whether a string is an all-day date (YYYY-MM-DD) or ISO dateTime."""
    time_str = time_str.strip()
    if len(time_str) == 10:
        datetime.strptime(time_str, '%Y-%m-%d')
        return {'date': time_str}
    else:
        datetime.fromisoformat(time_str)
        field = {'dateTime': time_str}
        if timezone:
            field['timeZone'] = timezone
        return field


def build_event_from_row(row, file_path, line_num):
    """Validates a CSV row and returns a formatted Google Calendar event dict."""
    summary = row.get('summary', '').strip()
    start_raw = row.get('start_datetime', '').strip()
    end_raw = row.get('end_datetime', '').strip()
    timezone = row.get('timezone', '').strip()

    if not summary or not start_raw or not end_raw:
        raise ValueError("Missing summary, start_datetime, or end_datetime.")

    unique_string = f"{summary}_{start_raw}".encode('utf-8')
    event_id = hashlib.sha256(unique_string).hexdigest()

    event = {
        'id': event_id,
        'status': 'confirmed',
        'summary': summary,
        'location': row.get('location', '').strip(),
        'description': row.get('description', '').strip(),
        'start': parse_time_field(start_raw, timezone),
        'end': parse_time_field(end_raw, timezone),
    }

    attendees_raw = row.get('attendees', '').strip()
    if attendees_raw:
        emails = [e.strip() for e in attendees_raw.replace(';', ',').split(',') if e.strip()]
        event['attendees'] = [{'email': email} for email in emails]

    color_id = row.get('color_id', '').strip()
    if color_id:
        event['colorId'] = color_id

    return event


def execute_batches(service, calendar_id, records_by_id, failed_rows, update_existing=True, is_retry=False):
    """Executes event inserts in batches, logging API failures to failed_rows."""
    conflicts_to_update = []
    rate_limited_ids = []

    def log_api_failure(req_id, reason):
        record = records_by_id[req_id]
        failed_rows.append({
            **record['raw_row'],
            'source_file': record['file_path'],
            'line_number': record['line_num'],
            'error_reason': reason
        })

    def batch_callback(request_id, response, exception):
        if exception is not None:
            if isinstance(exception, HttpError):
                status = exception.resp.status
                if status == 409:
                    if update_existing:
                        conflicts_to_update.append(request_id)
                    else:
                        print(f"Skipped (already exists): {records_by_id[request_id]['event']['summary']}")
                    return
                elif status in (403, 429, 500, 503) and not is_retry:
                    rate_limited_ids.append(request_id)
                    return
            print(f"API Error on '{records_by_id[request_id]['event']['summary']}': {exception}")
            log_api_failure(request_id, f"API Insert Error: {exception}")
        else:
            print(f"Created: {response.get('summary')} | {response.get('htmlLink')}")

    record_list = list(records_by_id.values())
    print(f"Uploading {len(record_list)} unique events in batches of {BATCH_SIZE}...")

    for i in range(0, len(record_list), BATCH_SIZE):
        chunk = record_list[i:i + BATCH_SIZE]
        batch = service.new_batch_http_request(callback=batch_callback)
        for rec in chunk:
            event = rec['event']
            batch.add(
                service.events().insert(calendarId=calendar_id, body=event),
                request_id=event['id']
            )
        batch.execute()
        if i + BATCH_SIZE < len(record_list):
            time.sleep(0.5)

    # Upsert: Patch existing events (including restoring 'cancelled' trashed events via status='confirmed')
    if update_existing and conflicts_to_update:
        print(f"Updating {len(conflicts_to_update)} existing events...")

        def patch_callback(req_id, resp, exc):
            if exc:
                print(f"Update failed for {req_id}: {exc}")
                log_api_failure(req_id, f"API Patch Error: {exc}")
            else:
                print(f"Updated: {resp.get('summary')}")

        for i in range(0, len(conflicts_to_update), BATCH_SIZE):
            chunk_ids = conflicts_to_update[i:i + BATCH_SIZE]
            patch_batch = service.new_batch_http_request(callback=patch_callback)
            for eid in chunk_ids:
                event_body = {k: v for k, v in records_by_id[eid]['event'].items() if k != 'id'}
                patch_batch.add(
                    service.events().patch(calendarId=calendar_id, eventId=eid, body=event_body),
                    request_id=eid
                )
            patch_batch.execute()

    # Retry rate-limited events once after backoff
    if rate_limited_ids:
        print(f"Retrying {len(rate_limited_ids)} rate-limited events after 3s backoff...")
        time.sleep(3)
        retry_map = {eid: records_by_id[eid] for eid in rate_limited_ids}
        execute_batches(
            service, calendar_id, retry_map, failed_rows,
            update_existing=update_existing, is_retry=True
        )


def write_error_log(failed_rows, error_file_path):
    """Exports all validation and API failures to errors.csv."""
    if not failed_rows:
        return

    base_fields = ['summary', 'location', 'description', 'start_datetime', 'end_datetime', 'timezone']
    extra_fields = []
    for row in failed_rows:
        for k in row.keys():
            if k not in base_fields and k not in ('source_file', 'line_number', 'error_reason') and k not in extra_fields:
                extra_fields.append(k)

    fieldnames = base_fields + extra_fields + ['source_file', 'line_number', 'error_reason']

    with open(error_file_path, mode='w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(failed_rows)

    print(f"Exported {len(failed_rows)} failed row(s) to '{error_file_path}'.")


def main():
    parser = argparse.ArgumentParser(description="Bulk upload CSV events to Google Calendar.")
    parser.add_argument('--source-dir', default=BASE_DIR, help=f"Directory to read CSVs from (default: {BASE_DIR})")
    parser.add_argument('--calendar', default='primary', help="Target Calendar ID (default: primary)")
    parser.add_argument('--no-update', dest='update', action='store_false', help="Skip existing events instead of updating them")
    parser.set_defaults(update=True)
    parser.add_argument('--dry-run', action='store_true', help="Validate CSVs without calling the API")
    args = parser.parse_args()

    # Find up to 15 CSV files inside the source directory
    search_pattern = os.path.join(args.source_dir, '*.csv')
    all_csvs = sorted(glob.glob(search_pattern))
    csv_files = [f for f in all_csvs if os.path.basename(f) != ERROR_LOG_FILE][:15]

    if not csv_files:
        print(f"No input CSV files found in '{args.source_dir}'.")
        return

    records_by_id = {}
    failed_rows = []

    print(f"Loading {len(csv_files)} CSV file(s) from '{args.source_dir}'...")

    for file_path in csv_files:
        with open(file_path, mode='r', encoding='utf-8-sig') as file:
            csv_reader = csv.DictReader(file)
            for line_num, row in enumerate(csv_reader, start=2):
                try:
                    event = build_event_from_row(row, file_path, line_num)
                    records_by_id[event['id']] = {
                        'event': event,
                        'raw_row': row,
                        'file_path': file_path,
                        'line_num': line_num
                    }
                except Exception as err:
                    print(f"Validation Warning [{file_path}:{line_num}]: {err}")
                    failed_rows.append({
                        **row,
                        'source_file': file_path,
                        'line_number': line_num,
                        'error_reason': f"Validation Error: {err}"
                    })

    print(f"Parsed {len(records_by_id)} unique valid events ({len(failed_rows)} invalid rows captured).")

    if args.dry_run:
        write_error_log(failed_rows, ERROR_LOG_PATH)
        print("Dry run complete. No events uploaded.")
        return

    if records_by_id:
        creds = None
        if os.path.exists(TOKEN_PATH):
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
                creds = flow.run_local_server(port=0)
            with open(TOKEN_PATH, 'w') as token:
                token.write(creds.to_json())

        service = build('calendar', 'v3', credentials=creds)
        execute_batches(service, args.calendar, records_by_id, failed_rows, update_existing=args.update)

    # Export any validation or API errors to errors.csv
    write_error_log(failed_rows, ERROR_LOG_PATH)

    print("All tasks finished.")


if __name__ == '__main__':
    main()