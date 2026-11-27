import os
import sys
import csv
import glob
import hashlib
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

        counts = {'created': 0, 'updated': 0, 'failed': 0}
        events_by_id = {ev['id']: ev for ev in events_to_sync}
        events_to_update = []

        def insert_callback(request_id, response, exception):
            ev = events_by_id.get(request_id, {})
            title = ev.get('summary', request_id)
            if exception is not None:
                if isinstance(exception, HttpError) and exception.resp.status == 409:
                    events_to_update.append(ev)
                else:
                    counts['failed'] += 1
                    print(f"[FAILED]  {title} -> {exception}")
            else:
                counts['created'] += 1
                print(f"[CREATED] {title} ({ev['start']['dateTime']}) | {response.get('htmlLink')}")

        batch = service.new_batch_http_request(callback=insert_callback)
        for i, event in enumerate(events_to_sync):
            batch.add(
                service.events().insert(calendarId='primary', body=event),
                request_id=event['id']
            )
            if (i + 1) % BATCH_SIZE == 0:
                batch.execute()
                batch = service.new_batch_http_request(callback=insert_callback)

        if len(events_to_sync) % BATCH_SIZE != 0:
            batch.execute()

        # Patch any existing events that returned 409 Conflict
        if events_to_update:
            def update_callback(request_id, response, exception):
                ev = events_by_id.get(request_id, {})
                title = ev.get('summary', request_id)
                if exception is not None:
                    counts['failed'] += 1
                    print(f"[FAILED]  {title} (update) -> {exception}")
                else:
                    counts['updated'] += 1
                    print(f"[UPDATED] {title} ({ev['start']['dateTime']}) | {response.get('htmlLink')}")

            update_batch = service.new_batch_http_request(callback=update_callback)
            for i, event in enumerate(events_to_update):
                patch_body = {k: v for k, v in event.items() if k != 'id'}
                update_batch.add(
                    service.events().patch(calendarId='primary', eventId=event['id'], body=patch_body),
                    request_id=event['id']
                )
                if (i + 1) % BATCH_SIZE == 0:
                    update_batch.execute()
                    update_batch = service.new_batch_http_request(callback=update_callback)

            if len(events_to_update) % BATCH_SIZE != 0:
                update_batch.execute()

        print("------------------------------------------")
        print(f"Summary: Created: {counts['created']} | Updated: {counts['updated']} | Failed: {counts['failed']}")
        print("------------------------------------------")

        if counts['failed'] > 0:
            sys.exit(1)

    except Exception as error:
        print(f"An error occurred: {error}")
        sys.exit(1)


if __name__ == '__main__':
    main()