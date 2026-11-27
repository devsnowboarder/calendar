import os
import sys
import csv
import glob
import hashlib
from datetime import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ['https://www.googleapis.com/auth/calendar']
CALENDAR_DIR = os.path.expanduser('~/PythonProject/calendar')
TOKEN_PATH = os.path.join(CALENDAR_DIR, 'token.json')
CREDENTIALS_PATH = os.path.join(CALENDAR_DIR, 'credentials.json')
BATCH_SIZE = 20


def normalize_dt(dt_str):
    if not dt_str:
        return ''
    try:
        return datetime.fromisoformat(dt_str.replace('Z', '+00:00')).isoformat()
    except ValueError:
        return dt_str.strip()


def has_event_changed(existing, desired):
    if (existing.get('summary') or '') != (desired.get('summary') or ''):
        return True
    if (existing.get('location') or '') != (desired.get('location') or ''):
        return True
    if (existing.get('description') or '') != (desired.get('description') or ''):
        return True

    ex_start = existing.get('start', {})
    de_start = desired.get('start', {})
    if normalize_dt(ex_start.get('dateTime')) != normalize_dt(de_start.get('dateTime')):
        return True

    ex_end = existing.get('end', {})
    de_end = desired.get('end', {})
    if normalize_dt(ex_end.get('dateTime')) != normalize_dt(de_end.get('dateTime')):
        return True

    return False


def execute_in_batches(service, requests, callback):
    batch = service.new_batch_http_request(callback=callback)
    for i, (req_id, req) in enumerate(requests):
        batch.add(req, request_id=req_id)
        if (i + 1) % BATCH_SIZE == 0:
            batch.execute()
            batch = service.new_batch_http_request(callback=callback)
    if len(requests) % BATCH_SIZE != 0:
        batch.execute()


def main():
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

    try:
        service = build('calendar', 'v3', credentials=creds)
        events_to_sync = []

        csv_pattern = os.path.join(CALENDAR_DIR, '*.csv')
        csv_files = sorted(glob.glob(csv_pattern))[:15]

        if not csv_files:
            print(f"No CSV files found in {CALENDAR_DIR}.")
            sys.exit(1)

        print(f"Loading {len(csv_files)} CSV file(s) from {CALENDAR_DIR}...")

        for file_path in csv_files:
            with open(file_path, mode='r', encoding='utf-8-sig') as file:
                csv_reader = csv.DictReader(file)

                for row in csv_reader:
                    unique_string = f"{row['summary']}_{row['start_datetime']}".encode('utf-8')
                    event_id = hashlib.sha256(unique_string).hexdigest()

                    event = {
                        'id': event_id,
                        'summary': row['summary'],
                        'location': row['location'],
                        'description': row['description'],
                        'start': {
                            'dateTime': row['start_datetime'],
                            'timeZone': row['timezone'],
                        },
                        'end': {
                            'dateTime': row['end_datetime'],
                            'timeZone': row['timezone'],
                        },
                    }
                    events_to_sync.append(event)

        print(f"Syncing {len(events_to_sync)} total event(s) in batches of {BATCH_SIZE}...")

        counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'failed': 0}
        events_by_id = {ev['id']: ev for ev in events_to_sync}
        existing_ids = []

        # 1. Try inserting new events
        def insert_callback(request_id, response, exception):
            ev = events_by_id.get(request_id, {})
            title = ev.get('summary', request_id)
            if exception is not None:
                if isinstance(exception, HttpError) and exception.resp.status == 409:
                    existing_ids.append(request_id)
                else:
                    counts['failed'] += 1
                    print(f"[FAILED]    {title} -> {exception}")
            else:
                counts['created'] += 1
                print(f"[CREATED]   {title} ({ev['start']['dateTime']}) | {response.get('htmlLink')}")

        insert_requests = [
            (ev['id'], service.events().insert(calendarId='primary', body=ev))
            for ev in events_to_sync
        ]
        execute_in_batches(service, insert_requests, insert_callback)

        # 2. Fetch existing events to see if any fields actually changed
        events_to_patch = []
        if existing_ids:
            def get_callback(request_id, response, exception):
                ev = events_by_id.get(request_id, {})
                title = ev.get('summary', request_id)
                if exception is not None:
                    counts['failed'] += 1
                    print(f"[FAILED]    {title} (fetch) -> {exception}")
                elif has_event_changed(response, ev):
                    events_to_patch.append(ev)
                else:
                    counts['unchanged'] += 1
                    print(f"[UNCHANGED] {title} ({ev['start']['dateTime']})")

            get_requests = [
                (ev_id, service.events().get(calendarId='primary', eventId=ev_id))
                for ev_id in existing_ids
            ]
            execute_in_batches(service, get_requests, get_callback)

        # 3. Patch only events that changed
        if events_to_patch:
            def patch_callback(request_id, response, exception):
                ev = events_by_id.get(request_id, {})
                title = ev.get('summary', request_id)
                if exception is not None:
                    counts['failed'] += 1
                    print(f"[FAILED]    {title} (update) -> {exception}")
                else:
                    counts['updated'] += 1
                    print(f"[UPDATED]   {title} ({ev['start']['dateTime']}) | {response.get('htmlLink')}")

            patch_requests = [
                (
                    ev['id'],
                    service.events().patch(
                        calendarId='primary',
                        eventId=ev['id'],
                        body={k: v for k, v in ev.items() if k != 'id'}
                    )
                )
                for ev in events_to_patch
            ]
            execute_in_batches(service, patch_requests, patch_callback)

        print("------------------------------------------------------------------")
        print(
            f"Summary: Created: {counts['created']} | "
            f"Updated: {counts['updated']} | "
            f"Unchanged: {counts['unchanged']} | "
            f"Failed: {counts['failed']}"
        )
        print("------------------------------------------------------------------")


        if counts['failed'] > 0:
            sys.exit(1)

    except Exception as error:
        print(f"An error occurred: {error}")
        sys.exit(1)


if __name__ == '__main__':
    main()