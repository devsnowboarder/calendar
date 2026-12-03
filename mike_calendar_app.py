import datetime
import html
import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
import pymysql.cursors

DB_HOST = 'fastsnowboarder.com'
DB_NAME = 'fastsnow_mikeCalendar'
DB_USER = 'fastsnow_calendar'
DB_PASSWORD = 'password123123'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_FILE = os.path.join(BASE_DIR, 'calendar.html')
CREDENTIALS_FILE = os.path.join(BASE_DIR, 'credentials.json')
TOKEN_FILE = os.path.join(BASE_DIR, 'token.json')

SCOPES = ['https://www.googleapis.com/auth/calendar']
TIMEZONE = 'America/Los_Angeles'

sql = """
    SELECT event_id, start_datetime, end_datetime, summary, location, description
    FROM calendar_events
    ORDER BY start_datetime ASC;
"""


def get_calendar_service():
  creds = None
  if os.path.exists(TOKEN_FILE):
    creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
  if not creds or not creds.valid:
    if creds and creds.expired and creds.refresh_token:
      creds.refresh(Request())
    else:
      flow = InstalledAppFlow.from_client_secrets_file(
          CREDENTIALS_FILE, SCOPES
      )
      creds = flow.run_local_server(port=0)
    with open(TOKEN_FILE, 'w', encoding='utf-8') as token:
      token.write(creds.to_json())
  return build('calendar', 'v3', credentials=creds)


def to_iso(dt_val):
  if isinstance(dt_val, datetime.datetime):
    return dt_val.strftime('%Y-%m-%dT%H:%M:%S')
  return str(dt_val).strip().replace(' ', 'T')


def sync_to_google_calendar(rows):
  service = get_calendar_service()
  synced = 0

  for row in rows:
    start_raw = row.get('start_datetime')
    end_raw = row.get('end_datetime')
    if not start_raw or not end_raw:
      continue

    # Deterministic base32hex ID (lowercase a-v and 0-9) prevents duplicate events
    raw_id = str(row.get('event_id') or '')
    gcal_id = f'mikeevent{raw_id}' if raw_id.isdigit() else None

    event_body = {
        'summary': str(row.get('summary') or ''),
        'location': str(row.get('location') or ''),
        'description': str(row.get('description') or ''),
        'start': {'dateTime': to_iso(start_raw), 'timeZone': TIMEZONE},
        'end': {'dateTime': to_iso(end_raw), 'timeZone': TIMEZONE},
    }

    if gcal_id:
      event_body['id'] = gcal_id
      try:
        service.events().update(
            calendarId='primary', eventId=gcal_id, body=event_body
        ).execute()
      except Exception:
        service.events().insert(calendarId='primary', body=event_body).execute()
    else:
      service.events().insert(calendarId='primary', body=event_body).execute()

    synced += 1

  print(f'Successfully synced {synced} events to Google Calendar')


try:
  connection = pymysql.connect(
      host=DB_HOST,
      port=3306,
      user=DB_USER,
      password=DB_PASSWORD,
      database=DB_NAME,
      cursorclass=pymysql.cursors.DictCursor,
  )

  with connection:
    with connection.cursor() as cursor:
      cursor.execute(sql)
      rows = cursor.fetchall()

  # 1. Build 5-column HTML table
  table_rows = []
  for row in rows:
    start_dt = html.escape(str(row.get('start_datetime') or ''))
    end_dt = html.escape(str(row.get('end_datetime') or ''))
    summary = html.escape(str(row.get('summary') or ''))
    location = html.escape(str(row.get('location') or ''))
    description = html.escape(str(row.get('description') or '')).replace(
        '\n', '<br>'
    )

    table_rows.append(f"""
        <tr>
            <td>{start_dt}</td>
            <td>{end_dt}</td>
            <td><strong>{summary}</strong></td>
            <td>{location}</td>
            <td>{description}</td>
        </tr>""")

  html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Mike's Calendar Events</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 40px;
            background-color: #429bf5;
            color: #212529;
        }}
        h1 {{
            margin-bottom: 8px;
            color: #000000;
            font-weight: bold;
        }}
        .count {{
            color: #e9f2fe;
            margin-bottom: 20px;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            background: #ffffff;
            box-shadow: 0 2px 8px rgba(0,0,0,0.15);
            border-radius: 8px;
            overflow: hidden;
        }}
        th, td {{
            padding: 12px 16px;
            text-align: left;
            border-bottom: 1px solid #dee2e6;
            vertical-align: top;
        }}
        th {{
            background-color: #1c64b5;
            color: #ffffff;
            font-weight: 600;
        }}
        tr:hover {{
            background-color: #f1f3f5;
        }}
    </style>
</head>
<body>
    <h1>Calendar Events</h1>
    <p class="count">Total events: {len(rows)}</p>
    <table>
        <thead>
            <tr>
                <th>Start Date &amp; Time</th>
                <th>End Date &amp; Time</th>
                <th>Summary</th>
                <th>Location</th>
                <th>Description</th>
            </tr>
        </thead>
        <tbody>
            {''.join(table_rows) if table_rows else '<tr><td colspan="5">No events found.</td></tr>'}
        </tbody>
    </table>
</body>
</html>
"""

  with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
    f.write(html_content)

  print(f'Successfully exported {len(rows)} events to {OUTPUT_FILE}')

  # 2. Push events to Google Calendar
  sync_to_google_calendar(rows)

except Exception as e:
  print(f'Error: {e}')