"""Automatic morning weather check.

Reads the next few days of calendar events, checks the forecast for each event's city
and date, and emails the participants when rain or strong heat is expected.
Meant to run on its own every morning through Windows Task Scheduler, so it does not
ask for confirmation. Each event is alerted only once (tracked in sent_alerts.json).
"""
import asyncio
import json
import os
from datetime import datetime

from mcp import ClientSession
from mcp.client.stdio import stdio_client

from main import CAL_SERVER, tool_text
from weather_agent import SERVER as WEATHER_SERVER

DAYS_AHEAD = 2  # check today and tomorrow
HERE = os.path.dirname(os.path.abspath(__file__))
SENT_FILE = os.path.join(HERE, "sent_alerts.json")


def log(text):
    print(f"[{datetime.now():%Y-%m-%d %H:%M}] {text}")


def load_sent():
    if os.path.exists(SENT_FILE):
        with open(SENT_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_sent(sent):
    with open(SENT_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(sent), f, indent=2)


async def morning_check():
    sent = load_sent()
    async with stdio_client(CAL_SERVER) as (cr, cw):
        async with ClientSession(cr, cw) as cal:
            await cal.initialize()
            async with stdio_client(WEATHER_SERVER) as (wr, ww):
                async with ClientSession(wr, ww) as wx:
                    await wx.initialize()
                    data = json.loads(await tool_text(cal, "upcoming_events", {"days": DAYS_AHEAD}))
                    if isinstance(data, dict):
                        log(f"Could not read the calendar: {data.get('error')}")
                        return
                    if not data:
                        log(f"No events in the next {DAYS_AHEAD} days.")
                        return

                    for ev in data:
                        key = f"{ev['title']}|{ev['date']}|{ev['when']}"
                        if not ev["location"]:
                            log(f"{ev['title']} ({ev['when']}): no location, skipped")
                            continue
                        if not ev["attendees"]:
                            log(f"{ev['title']} ({ev['when']}): no participants, skipped")
                            continue
                        if key in sent:
                            log(f"{ev['title']} ({ev['when']}): alert already sent, skipped")
                            continue

                        weather = await tool_text(wx, "get_weather",
                                                  {"city": ev["location"], "date": ev["date"]})
                        if "Umbrella needed: YES" not in weather:
                            log(f"{ev['title']} ({ev['when']}, {ev['location']}): weather fine")
                            continue

                        reason = weather.split("because ", 1)[-1].rstrip(".")
                        subject = f"Weather alert for {ev['title']} on {ev['when']}"
                        body = (f"Hi,\n\nThis is a reminder about '{ev['title']}' on {ev['when']} "
                                f"in {ev['location']}.\n\nThe forecast shows {reason}, so please "
                                f"carry an umbrella.\n\nWeather Alert Assistant")
                        status = await tool_text(wx, "send_email",
                                                 {"to": ev["attendees"], "subject": subject, "body": body})
                        log(f"{ev['title']} ({ev['when']}, {ev['location']}): {status}")
                        if not status.startswith("Failed"):
                            sent.add(key)
    save_sent(sent)


if __name__ == "__main__":
    log("Morning check started")
    try:
        asyncio.run(morning_check())
    except Exception as e:
        log(f"Error: {e}")
    log("Morning check finished")
