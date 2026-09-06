#!/usr/bin/env python3
"""
Sync a TeamSnap team schedule (ICS feed) onto a Google Calendar.

- Creates new games/events found in the TeamSnap feed
- Updates events already on the calendar if time/location/summary changed
- Deletes events from the calendar that were cancelled or removed in TeamSnap

Designed to run repeatedly (e.g. every 30 min via GitHub Actions). It is
idempotent: running it twice in a row with no changes upstream makes zero
calendar writes.

Required environment variables:
    TEAMSNAP_ICS_URL           TeamSnap calendar feed URL (https://, not webcal://)
    GOOGLE_CALENDAR_ID         Target Google Calendar ID
    GOOGLE_SERVICE_ACCOUNT_JSON  Full JSON contents of a Google service account key

Optional:
    DEFAULT_TIMEZONE           IANA tz name used for events without explicit tz
                                (default: America/New_York)
"""

import os
import sys
import json
import logging
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from icalendar import Calendar
from google.oauth2 import service_account
from googleapiclient.discovery import build

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("teamsnap-sync")

SCOPES = ["https://www.googleapis.com/auth/calendar"]
SYNC_TAG = "true"  # value used to mark events this script owns


def get_env(name, required=True, default=None):
    val = os.environ.get(name, default)
    if required and not val:
        log.error(f"Missing required environment variable: {name}")
        sys.exit(1)
    return val


def normalize_feed_url(url: str) -> str:
    if url.startswith("webcal://"):
        return "https://" + url[len("webcal://"):]
    return url


def fetch_teamsnap_events(ics_url: str):
    """Download and parse the TeamSnap ICS feed into a list of normalized dicts."""
    resp = requests.get(ics_url, timeout=30)
    resp.raise_for_status()
    cal = Calendar.from_ical(resp.content)

    events = []
    for component in cal.walk():
        if component.name != "VEVENT":
            continue

        uid = str(component.get("UID"))
        summary = str(component.get("SUMMARY", "")).strip()
        location = str(component.get("LOCATION", "")).strip()
        description = str(component.get("DESCRIPTION", "")).strip()
        status = str(component.get("STATUS", "")).upper()  # e.g. CANCELLED

        dtstart = component.get("DTSTART").dt
        dtend = component.get("DTEND").dt if component.get("DTEND") else dtstart

        is_all_day = isinstance(dtstart, date) and not isinstance(dtstart, datetime)

        events.append({
            "uid": uid,
            "summary": summary,
            "location": location,
            "description": description,
            "cancelled": status == "CANCELLED",
            "start": dtstart,
            "end": dtend,
            "all_day": is_all_day,
        })

    log.info(f"Parsed {len(events)} events from TeamSnap feed")
    return events


def to_google_time(dt, all_day: bool, tz_name: str):
    if all_day:
        return {"date": dt.isoformat()}
    if dt.tzinfo is None:
        return {"dateTime": dt.isoformat(), "timeZone": tz_name}
    return {"dateTime": dt.isoformat()}


def build_event_body(ts_event, tz_name):
    return {
        "summary": ts_event["summary"] or "TeamSnap Event",
        "location": ts_event["location"],
        "description": ts_event["description"],
        "start": to_google_time(ts_event["start"], ts_event["all_day"], tz_name),
        "end": to_google_time(ts_event["end"], ts_event["all_day"], tz_name),
        "extendedProperties": {
            "private": {
                "teamsnap_uid": ts_event["uid"],
                "teamsnap_sync": SYNC_TAG,
            }
        },
    }


def normalize_event_time(value):
    """Return a comparable value for a Google Calendar date/dateTime object."""
    if "date" in value:
        return ("date", value["date"])

    raw = value.get("dateTime")
    if not raw:
        return (None, None)

    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None and value.get("timeZone"):
            dt = dt.replace(tzinfo=ZoneInfo(value["timeZone"]))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        return ("dateTime", dt.isoformat())
    except (ValueError, ZoneInfoNotFoundError):
        # Fall back to the raw value if Google ever returns an unexpected format.
        return ("dateTime", raw)


def event_needs_update(existing, ts_event, tz_name):
    """Compare only the fields we manage; ignore Google-added metadata."""
    desired = build_event_body(ts_event, tz_name)

    if existing.get("summary", "") != desired["summary"]:
        return True
    if existing.get("location", "") != desired["location"]:
        return True
    if existing.get("description", "") != desired["description"]:
        return True
    if normalize_event_time(existing.get("start", {})) != normalize_event_time(
        desired["start"]
    ):
        return True
    if normalize_event_time(existing.get("end", {})) != normalize_event_time(
        desired["end"]
    ):
        return True
    return False


def get_synced_events(service, calendar_id):
    """Return {teamsnap_uid: google_event} for every event this script owns."""
    existing = {}
    page_token = None
    while True:
        resp = service.events().list(
            calendarId=calendar_id,
            privateExtendedProperty=f"teamsnap_sync={SYNC_TAG}",
            pageToken=page_token,
            showDeleted=False,
            singleEvents=True,
            maxResults=250,
        ).execute()

        for item in resp.get("items", []):
            uid = item.get("extendedProperties", {}).get("private", {}).get("teamsnap_uid")
            if uid:
                existing[uid] = item

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    log.info(f"Found {len(existing)} previously-synced events on the calendar")
    return existing


def main():
    ics_url = normalize_feed_url(get_env("TEAMSNAP_ICS_URL"))
    calendar_id = get_env("GOOGLE_CALENDAR_ID")
    sa_json = get_env("GOOGLE_SERVICE_ACCOUNT_JSON")
    tz_name = get_env("DEFAULT_TIMEZONE", required=False, default="America/New_York")

    creds_info = json.loads(sa_json)
    creds = service_account.Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    service = build("calendar", "v3", credentials=creds)

    ts_events = fetch_teamsnap_events(ics_url)
    existing = get_synced_events(service, calendar_id)

    created = updated = deleted = unchanged = 0
    seen_uids = set()

    for ts_event in ts_events:
        uid = ts_event["uid"]
        seen_uids.add(uid)
        current = existing.get(uid)

        if ts_event["cancelled"]:
            if current:
                service.events().delete(calendarId=calendar_id, eventId=current["id"]).execute()
                log.info(f"Deleted (cancelled in TeamSnap): {ts_event['summary']}")
                deleted += 1
            continue

        body = build_event_body(ts_event, tz_name)

        if current is None:
            service.events().insert(calendarId=calendar_id, body=body).execute()
            log.info(f"Created: {ts_event['summary']} @ {ts_event['start']}")
            created += 1
        elif event_needs_update(current, ts_event, tz_name):
            service.events().update(
                calendarId=calendar_id, eventId=current["id"], body=body
            ).execute()
            log.info(f"Updated: {ts_event['summary']} @ {ts_event['start']}")
            updated += 1
        else:
            unchanged += 1

    # Anything synced previously but no longer in the feed at all = removed upstream
    for uid, current in existing.items():
        if uid not in seen_uids:
            service.events().delete(calendarId=calendar_id, eventId=current["id"]).execute()
            log.info(f"Deleted (removed from TeamSnap): {current.get('summary')}")
            deleted += 1

    log.info(
        f"Sync complete. Created: {created}, Updated: {updated}, "
        f"Deleted: {deleted}, Unchanged: {unchanged}"
    )


if __name__ == "__main__":
    main()
