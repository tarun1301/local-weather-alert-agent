import asyncio
import os
import sys
from datetime import datetime, timedelta
import ollama
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from weather_agent import weather_agent, mcp_tools_to_ollama, MODEL

HERE = os.path.dirname(os.path.abspath(__file__))
CAL_SERVER = StdioServerParameters(command=sys.executable,
                                   args=[os.path.join(HERE, "calendar_server.py")])
OPTIONS = {"temperature": 0, "num_gpu": 0}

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
    "from the date list below. If the date, time or an attendee's email address is missing, "
    "ask the user for it in plain everyday words (for example 'What day and time should I "
    "schedule it, and what is Ravi's email address?'). Never ask the user for ISO format, "
    "never mention tool names and never say an event was created. Reply briefly in plain text."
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

def route(text):
    r = ollama.chat(model=MODEL, options=OPTIONS, messages=[
        {"role": "system", "content": ROUTER_PROMPT},
        {"role": "user", "content": text}])
    answer = (r.message.content or "").strip().lower()
    if "weather" in answer:
        return "weather"
    if "calendar" in answer:
        return "calendar"
    return "other"

async def calendar_agent(user_message, max_rounds=5):
    async with stdio_client(CAL_SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = mcp_tools_to_ollama((await session.list_tools()).tools)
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
                            print("\n  About to create this event:")
                            print(f"    Title:     {args.get('title')}")
                            print(f"    Start:     {args.get('start')}")
                            print(f"    End:       {args.get('end') or '30 minutes after start'}")
                            print(f"    Attendees: {', '.join(args.get('attendees') or []) or 'none'}")
                            ok = input("  Create it and send invites? (yes/no): ").strip().lower()
                            if ok in ("yes", "y"):
                                print(f"  [mcp tool] {name}({args})")
                                result = await session.call_tool(name, args)
                                text = "\n".join(c.text for c in result.content if hasattr(c, "text"))
                                status = text
                            else:
                                text = "The user cancelled. Do not create the event."
                                status = "Event not created (cancelled)."
                    else:
                        print(f"  [mcp tool] {name}({args})")
                        result = await session.call_tool(name, args)
                        text = "\n".join(c.text for c in result.content if hasattr(c, "text"))
                    messages.append({"role": "tool", "content": text, "tool_name": name})
            if status:
                reply = f"{reply}\n\n[Status] {status}"
            return reply or "Sorry, I couldn't finish that request."

if __name__ == "__main__":
    print("Assistant ready (weather alerts and calendar). Type 'exit' to stop.")
    while True:
        text = input("You: ")
        if text.strip().lower() in ("exit", "quit"):
            break
        agent = route(text)
        print(f"  [router] {agent}")
        if agent == "weather":
            reply = asyncio.run(weather_agent(text))
        elif agent == "calendar":
            reply = asyncio.run(calendar_agent(text))
        else:
            reply = "I can help with weather alerts and calendar events. Try asking about the weather or scheduling a meeting."
        print("Assistant:", reply)