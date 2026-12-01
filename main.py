import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
import ollama
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from weather_agent import weather_agent, mcp_tools_to_ollama, MODEL, SERVER as WEATHER_SERVER

HERE = os.path.dirname(os.path.abspath(__file__))
CAL_SERVER = StdioServerParameters(command=sys.executable,
                                   args=[os.path.join(HERE, "calendar_server.py")])
OPTIONS = {"temperature": 0, "num_gpu": 0}

WEATHER_WORDS = ("weather", "rain", "umbrella", "forecast")
EVENT_WORDS = ("event", "meeting", "calendar", "schedule")

ROUTER_PROMPT = (
    "Classify the user's message. Answer with exactly one word: "
    "weather (anything about weather, rain or umbrella alerts), "
    "calendar (creating, scheduling or listing meetings and events), "
    "or other."
)

CAL_PROMPT = (
    "You are a calendar assistant. Use create_event to schedule meetings and send invites, "
    "and list_events to show upcoming events. When calling a tool, write dates and times in "
    "ISO format like 2026-11-26T15:00. Do not calculate dates yourself: always take the date "
    "from the date list below. If the user mentions a city for the meeting, pass it as the "
    "location. If the date, time or an attendee's email address is missing, ask the user "
    "for it in plain everyday words, naming only the people the user mentioned (for example "
    "'What day and time should I schedule it, and who should I invite?'). "
    "Never ask the user for ISO format, never mention tool names and never say an event "
    "was created. Reply briefly in plain text."
)


def date_guide():
    now = datetime.now()
    lines = [f"Current time: {now:%I:%M %p} (Asia/Kolkata)",
             f"Today: {now:%A} {now:%Y-%m-%d}",
             f"Tomorrow: {now + timedelta(days=1):%A} {now + timedelta(days=1):%Y-%m-%d}"]
    for i in range(2, 8):
        d = now + timedelta(days=i)
        lines.append(f"{d:%A}: {d:%Y-%m-%d}")
    return "Date list:\n" + "\n".join(lines)


def pretty(iso_text):
    try:
        return datetime.fromisoformat(iso_text).strftime("%a %d %b %Y, %I:%M %p")
    except (TypeError, ValueError):
        return str(iso_text)


def route(text):
    t = text.lower()
    if any(w in t for w in WEATHER_WORDS) and any(w in t for w in EVENT_WORDS):
        return "event_weather"
    r = ollama.chat(model=MODEL, options=OPTIONS, messages=[
        {"role": "system", "content": ROUTER_PROMPT},
        {"role": "user", "content": text}])
    answer = (r.message.content or "").strip().lower()
    if "weather" in answer:
        return "weather"
    if "calendar" in answer:
        return "calendar"
    return "other"


async def tool_text(session, name, args):
    result = await session.call_tool(name, args)
    return "\n".join(c.text for c in result.content if hasattr(c, "text"))


async def calendar_agent(user_message, max_rounds=5):
    async with stdio_client(CAL_SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = mcp_tools_to_ollama((await session.list_tools()).tools)
            tools = [t for t in tools if t["function"]["name"] != "upcoming_events"]
            messages = [
                {"role": "system", "content": f"{CAL_PROMPT}\n\n{date_guide()}"},
                {"role": "user", "content": user_message},
            ]
            status = ""
            reply = ""
            for _ in range(max_rounds):
                response = ollama.chat(model=MODEL, messages=messages, tools=tools, options=OPTIONS)
                msg = response.message
                if not msg.tool_calls:
                    reply = msg.content or "Done."
                    break
                messages.append(msg)
                for call in msg.tool_calls:
                    name = call.function.name
                    args = call.function.arguments or {}
                    if name == "create_event":
                        if status:
                            text = "Already handled for this request. Do not create another event."
                        else:
                            end_text = pretty(args.get("end")) if args.get("end") else "30 minutes after start"
                            print("\n  About to create this event:")
                            print(f"    Title:     {args.get('title')}")
                            print(f"    Start:     {pretty(args.get('start'))}")
                            print(f"    End:       {end_text}")
                            print(f"    Location:  {args.get('location') or 'none'}")
                            print(f"    Attendees: {', '.join(args.get('attendees') or []) or 'none'}")
                            ok = input("  Create it and send invites? (yes/no): ").strip().lower()
                            if ok in ("yes", "y"):
                                print(f"  [mcp tool] {name}({args})")
                                text = await tool_text(session, name, args)
                                status = text
                            else:
                                text = "The user cancelled. Do not create the event."
                                status = "Event not created (cancelled)."
                    else:
                        print(f"  [mcp tool] {name}({args})")
                        text = await tool_text(session, name, args)
                    messages.append({"role": "tool", "content": text, "tool_name": name})
            if status:
                reply = f"{reply}\n\n[Status] {status}"
            return reply or "Sorry, I couldn't finish that request."


async def event_weather_check(days=7):
    async with stdio_client(CAL_SERVER) as (cr, cw):
        async with ClientSession(cr, cw) as cal:
            await cal.initialize()
            async with stdio_client(WEATHER_SERVER) as (wr, ww):
                async with ClientSession(wr, ww) as wx:
                    await wx.initialize()
                    print(f"  [mcp tool] upcoming_events({{'days': {days}}})")
                    data = json.loads(await tool_text(cal, "upcoming_events", {"days": days}))
                    if isinstance(data, dict):
                        return f"Could not read your calendar: {data.get('error')}"
                    if not data:
                        return f"You have no events in the next {days} days."

                    report = []
                    alerts = []
                    for ev in data:
                        label = f"{ev['title']} ({ev['when']}"
                        if not ev["location"]:
                            report.append(f"- {label}): no location set, skipped")
                            continue
                        args = {"city": ev["location"], "date": ev["date"]}
                        print(f"  [mcp tool] get_weather({args})")
                        weather = await tool_text(wx, "get_weather", args)
                        if "Umbrella needed: YES" in weather:
                            reason = weather.split("because ", 1)[-1].rstrip(".")
                            line = f"- {label}, {ev['location']}): umbrella needed, {reason}"
                            if ev["attendees"]:
                                alerts.append((ev, reason))
                            else:
                                line += " (no participants to alert)"
                            report.append(line)
                        elif "Umbrella needed: NO" in weather:
                            report.append(f"- {label}, {ev['location']}): weather looks fine")
                        else:
                            report.append(f"- {label}, {ev['location']}): {weather}")

                    summary = "Weather for your upcoming events:\n" + "\n".join(report)
                    if not alerts:
                        return summary + "\n\nNo alerts needed."

                    print("\n" + summary)
                    print("\n  Alerts to send:")
                    for ev, reason in alerts:
                        print(f"    {ev['title']} ({ev['when']}) -> {', '.join(ev['attendees'])}")
                    ok = input("  Send these alerts? (yes/no): ").strip().lower()
                    if ok not in ("yes", "y"):
                        return "[Status] Alerts not sent (cancelled)."

                    statuses = []
                    for ev, reason in alerts:
                        subject = f"Weather alert for {ev['title']} on {ev['when']}"
                        body = (f"Hi,\n\nThis is a reminder about '{ev['title']}' on {ev['when']} "
                                f"in {ev['location']}.\n\nThe forecast shows {reason}, so please "
                                f"carry an umbrella.\n\nWeather Alert Assistant")
                        print(f"  [mcp tool] send_email(to={ev['attendees']})")
                        statuses.append(await tool_text(wx, "send_email",
                                                        {"to": ev["attendees"], "subject": subject, "body": body}))
                    return "[Status] " + "\n[Status] ".join(statuses)


if __name__ == "__main__":
    print("Assistant ready (weather alerts and calendar). Type 'exit' to stop.")
    while True:
        text = input("You: ")
        if text.strip().lower() in ("exit", "quit"):
            break
        agent = route(text)
        print(f"  [router] {agent}")
        if agent == "event_weather":
            reply = asyncio.run(event_weather_check())
        elif agent == "weather":
            reply = asyncio.run(weather_agent(text))
        elif agent == "calendar":
            reply = asyncio.run(calendar_agent(text))
        else:
            reply = "I can help with weather alerts and calendar events. Try asking about the weather or scheduling a meeting."
        print("Assistant:", reply)