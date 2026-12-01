import asyncio
import contextlib
import io
import json

import ollama
import streamlit as st
from mcp import ClientSession
from mcp.client.stdio import stdio_client

from main import route, CAL_PROMPT, CAL_SERVER, OPTIONS, date_guide, pretty, tool_text
from weather_agent import weather_agent, mcp_tools_to_ollama, MODEL, SERVER as WEATHER_SERVER

MAX_HISTORY = 6  # how many earlier messages the calendar agent remembers


def run(coro):
    return asyncio.run(coro)


# ---------- Weather agent (same agent as before, steps captured for the page) ----------

def run_weather(text):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        reply = run(weather_agent(text))
    steps = [line.strip().replace("[mcp tool] ", "") for line in buf.getvalue().splitlines() if line.strip()]
    return reply, steps


# ---------- Calendar agent: remembers the conversation, stops before creating ----------

async def calendar_plan(user_message, history=None, max_rounds=5):
    steps = []
    async with stdio_client(CAL_SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = mcp_tools_to_ollama((await session.list_tools()).tools)
            tools = [t for t in tools if t["function"]["name"] != "upcoming_events"]
            messages = [{"role": "system", "content": f"{CAL_PROMPT}\n\n{date_guide()}"}]
            messages += history or []
            messages.append({"role": "user", "content": user_message})
            for _ in range(max_rounds):
                msg = ollama.chat(model=MODEL, messages=messages, tools=tools, options=OPTIONS).message
                if not msg.tool_calls:
                    return {"reply": msg.content or "Done.", "steps": steps}
                messages.append(msg)
                for call in msg.tool_calls:
                    name = call.function.name
                    args = dict(call.function.arguments or {})
                    if name == "create_event":
                        steps.append(f"create_event({args}) waiting for confirmation")
                        return {"pending": {"type": "event", "args": args}, "steps": steps}
                    steps.append(f"{name}({args})")
                    text = await tool_text(session, name, args)
                    messages.append({"role": "tool", "content": text, "tool_name": name})
            return {"reply": "Sorry, I couldn't finish that request.", "steps": steps}


async def create_event(args):
    async with stdio_client(CAL_SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await tool_text(session, "create_event", args)


# ---------- Event weather check: builds the alert list, sends only after confirmation ----------

async def event_weather_plan(days=7):
    steps = []
    async with stdio_client(CAL_SERVER) as (cr, cw):
        async with ClientSession(cr, cw) as cal:
            await cal.initialize()
            async with stdio_client(WEATHER_SERVER) as (wr, ww):
                async with ClientSession(wr, ww) as wx:
                    await wx.initialize()
                    steps.append(f"upcoming_events({{'days': {days}}})")
                    data = json.loads(await tool_text(cal, "upcoming_events", {"days": days}))
                    if isinstance(data, dict):
                        return {"reply": f"Could not read your calendar: {data.get('error')}", "steps": steps}
                    if not data:
                        return {"reply": f"You have no events in the next {days} days.", "steps": steps}

                    report, alerts = [], []
                    for ev in data:
                        label = f"{ev['title']} ({ev['when']}"
                        if not ev["location"]:
                            report.append(f"- {label}): no location set, skipped")
                            continue
                        args = {"city": ev["location"], "date": ev["date"]}
                        steps.append(f"get_weather({args})")
                        weather = await tool_text(wx, "get_weather", args)
                        if "Umbrella needed: YES" in weather:
                            reason = weather.split("because ", 1)[-1].rstrip(".")
                            line = f"- {label}, {ev['location']}): umbrella needed, {reason}"
                            if ev["attendees"]:
                                alerts.append([ev, reason])
                            else:
                                line += " (no participants to alert)"
                            report.append(line)
                        elif "Umbrella needed: NO" in weather:
                            report.append(f"- {label}, {ev['location']}): weather looks fine")
                        else:
                            report.append(f"- {label}, {ev['location']}): {weather}")

                    summary = "Weather for your upcoming events:\n\n" + "\n".join(report)
                    if not alerts:
                        return {"reply": summary + "\n\nNo alerts needed.", "steps": steps}
                    return {"reply": summary, "pending": {"type": "alerts", "alerts": alerts}, "steps": steps}


async def send_alerts(alerts):
    out = []
    async with stdio_client(WEATHER_SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for ev, reason in alerts:
                subject = f"Weather alert for {ev['title']} on {ev['when']}"
                body = (f"Hi,\n\nThis is a reminder about '{ev['title']}' on {ev['when']} "
                        f"in {ev['location']}.\n\nThe forecast shows {reason}, so please "
                        f"carry an umbrella.\n\nWeather Alert Assistant")
                out.append(await tool_text(session, "send_email",
                                           {"to": ev["attendees"], "subject": subject, "body": body}))
    return out


# ---------- Page ----------

st.set_page_config(page_title="Local AI Assistant")
st.title("Local AI Assistant")
st.caption("Weather alerts and Google Calendar events, running on a local model")

for key, default in (("messages", []), ("pending", None), ("followup", None)):
    if key not in st.session_state:
        st.session_state[key] = default


def add(role, content, steps=None):
    st.session_state.messages.append({"role": role, "content": content, "steps": steps or []})


with st.sidebar:
    st.subheader("Try asking")
    st.markdown(
        "- What's the weather tomorrow in Chennai?\n"
        "- Check today's weather in Chennai and alert the users if needed\n"
        "- Schedule a meeting called Team lunch tomorrow at 1 PM in Chennai with someone@gmail.com\n"
        "- Set up a call with Ravi (then answer its question)\n"
        "- What events do I have this week?\n"
        "- Check the weather for my upcoming meetings"
    )
    st.caption(f"Model: {MODEL} on Ollama")
    if st.button("Clear chat"):
        st.session_state.messages = []
        st.session_state.pending = None
        st.session_state.followup = None
        st.rerun()

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m["steps"]:
            with st.expander("Steps"):
                st.code("\n".join(m["steps"]), language=None)

pending = st.session_state.pending
if pending:
    with st.container(border=True):
        if pending["type"] == "event":
            a = pending["args"]
            end_text = pretty(a.get("end")) if a.get("end") else "30 minutes after start"
            st.markdown("**Create this event and send the invites?**")
            st.markdown(
                f"Title: {a.get('title')}  \n"
                f"Start: {pretty(a.get('start'))}  \n"
                f"End: {end_text}  \n"
                f"Location: {a.get('location') or 'none'}  \n"
                f"Attendees: {', '.join(a.get('attendees') or []) or 'none'}"
            )
        else:
            st.markdown("**Send these weather alerts?**")
            for ev, _ in pending["alerts"]:
                st.markdown(f"- {ev['title']} ({ev['when']}) to {', '.join(ev['attendees'])}")

        col1, col2 = st.columns(2)
        if col1.button("Confirm", type="primary", use_container_width=True):
            with st.spinner("Working..."):
                if pending["type"] == "event":
                    status = run(create_event(pending["args"]))
                    add("assistant", f"[Status] {status}", [f"create_event({pending['args']})"])
                else:
                    statuses = run(send_alerts(pending["alerts"]))
                    add("assistant", "\n\n".join(f"[Status] {s}" for s in statuses),
                        [f"send_email(to={ev['attendees']})" for ev, _ in pending["alerts"]])
            st.session_state.pending = None
            st.session_state.followup = None
            st.rerun()
        if col2.button("Cancel", use_container_width=True):
            add("assistant", "Cancelled. Nothing was created or sent.")
            st.session_state.pending = None
            st.session_state.followup = None
            st.rerun()

prompt = st.chat_input("Type a request", disabled=bool(pending))
if prompt:
    add("user", prompt)
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            followup = st.session_state.followup
            if followup:
                # The assistant asked a question last time, so this message is the answer.
                agent = followup["agent"]
                history = followup["history"]
                steps = [f"router: {agent} (follow-up, using conversation memory)"]
            else:
                agent = route(prompt)
                history = []
                steps = [f"router: {agent}"]

            if agent == "weather":
                reply, weather_steps = run_weather(prompt)
                result = {"reply": reply}
                steps += weather_steps
            elif agent == "calendar":
                result = run(calendar_plan(prompt, history))
                steps += result.get("steps", [])
            elif agent == "event_weather":
                result = run(event_weather_plan())
                steps += result.get("steps", [])
            else:
                result = {"reply": "I can help with weather alerts and calendar events. "
                                   "Try asking about the weather or scheduling a meeting."}

    reply = result.get("reply") or "Here are the event details. Please confirm below."

    # Conversation memory: if the calendar agent asked a question, remember this exchange
    # so the next message is treated as the answer.
    if agent == "calendar" and not result.get("pending") and reply.strip().endswith("?"):
        new_history = history + [{"role": "user", "content": prompt},
                                 {"role": "assistant", "content": reply}]
        st.session_state.followup = {"agent": "calendar", "history": new_history[-MAX_HISTORY:]}
    else:
        st.session_state.followup = None

    add("assistant", reply, steps)
    st.session_state.pending = result.get("pending")
    st.rerun()
