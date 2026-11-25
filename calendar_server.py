import os
from datetime import datetime, timedelta, timezone
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("calendar")
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(HERE, "token.json")
TZ = "Asia/Kolkata"

def _calendar():
    creds = Credentials.from_authorized_user_file(TOKEN)
    if not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN, "w") as f:
            f.write(creds.to_json())
    return build("calendar", "v3", credentials=creds, cache_discovery=False)

@mcp.tool()
def create_event(title: str, start: str, end: str = "", attendees: list[str] | None = None,
                 description: str = "") -> str:
    """Create a Google Calendar event and email invitations to the attendees.
    start and end are local times in ISO format like 2026-11-26T15:00.
    If end is empty, the event lasts 30 minutes. attendees is a list of email addresses."""
    try:
        start_dt = datetime.fromisoformat(start)
        end_dt = datetime.fromisoformat(end) if end else start_dt + timedelta(minutes=30)
        attendees = attendees or []
        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": TZ},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": TZ},
            "attendees": [{"email": a} for a in attendees],
        }
        ev = _calendar().events().insert(calendarId="primary", body=body,
                                         sendUpdates="all").execute()
        msg = f"Event '{title}' created for {start_dt:%a %d %b %Y, %I:%M %p} to {end_dt:%I:%M %p}"
        if attendees:
            msg += f", invites sent to {', '.join(attendees)}"
        return msg + f". Link: {ev.get('htmlLink', '')}"
    except Exception as e:
        return f"Failed to create event: {e}"

@mcp.tool()
def list_events(days: int = 7) -> str:
    """List upcoming calendar events for the next given number of days."""
    try:
        now = datetime.now(timezone.utc)
        result = _calendar().events().list(
            calendarId="primary", timeMin=now.isoformat(),
            timeMax=(now + timedelta(days=int(days))).isoformat(),
            singleEvents=True, orderBy="startTime").execute()
        items = result.get("items", [])
        if not items:
            return f"No events in the next {days} days."
        lines = []
        for e in items:
            start = e["start"].get("dateTime") or e["start"].get("date")
            try:
                when = datetime.fromisoformat(start).strftime("%a %d %b, %I:%M %p")
            except ValueError:
                when = start
            lines.append(f"{when}: {e.get('summary', '(no title)')}")
        return "\n".join(lines)
    except Exception as e:
        return f"Failed to list events: {e}"

if __name__ == "__main__":
    mcp.run()