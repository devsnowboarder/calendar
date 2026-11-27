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
had_errors = False


def batch_callback(request_id, response, exception):
    global had_errors
    if exception is not None:
        if isinstance(exception, HttpError) and exception.resp.status == 409:
            print(f"Event skipped (already exists): Request ID {request_id}")
        else:
            had_errors = True
            print(f"Error creating event: {exception}")
    else:
        print(f"Event created: {response.get('summary')} | Link: {response.get('htmlLink')}")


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
        events_to_create = []

        # Find up to 15 CSV files in ~/PythonProject/calendar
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
                    events_to_create.append(event)

        print(f"Uploading {len(events_to_create)} total events in batches of {BATCH_SIZE}...")

        batch = service.new_batch_http_request(callback=batch_callback)

        for i, event in enumerate(events_to_create):
            batch.add(service.events().insert(calendarId='primary', body=event))

            if (i + 1) % BATCH_SIZE == 0:
                batch.execute()
                batch = service.new_batch_http_request(callback=batch_callback)

        if len(events_to_create) % BATCH_SIZE != 0:
            batch.execute()

        if had_errors:
            print("Completed with API errors.")
            sys.exit(1)

        print("All events processed.")

    except Exception as error:
        print(f"An error occurred: {error}")
        sys.exit(1)


if __name__ == '__main__':
    main()