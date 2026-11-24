import asyncio
import json
import os
import sys
from datetime import datetime
import ollama
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

MODEL = "qwen2.5:7b"
HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = StdioServerParameters(command=sys.executable,
                               args=[os.path.join(HERE, "weather_email_server.py")])

with open(os.path.join(HERE, "users.json"), "r", encoding="utf-8") as f:
    USERS = json.load(f)

PROMPT = (
    "You are a weather alert assistant. To check the weather, call get_weather. "
    "If the send_email tool is available after checking the weather, call it once to all users "
    "with a short, friendly subject and body that tells them to take an umbrella and why. "
    "If send_email is not available, just tell the user the weather. "
    "Never mention tool names and never say an email was sent. "
    f"The users are: {', '.join(USERS)}. Reply briefly in plain text."
)

EMAIL_WORDS = ("alert", "email", "mail", "notify", "send", "inform")

def mcp_tools_to_ollama(tools):
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description or "",
                          "parameters": t.inputSchema}} for t in tools]

async def call_tool(session, name, args):
    print(f"  [mcp tool] {name}({args})")
    result = await session.call_tool(name, args)
    return "\n".join(c.text for c in result.content if hasattr(c, "text"))

async def weather_agent(user_message, max_rounds=5):
    async with stdio_client(SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            all_tools = mcp_tools_to_ollama((await session.list_tools()).tools)
            wants_email = any(w in user_message.lower() for w in EMAIL_WORDS)
            tools = [t for t in all_tools if t["function"]["name"] != "send_email"]
            today = datetime.now().strftime("%A, %d %B %Y")
            messages = [
                {"role": "system", "content": f"{PROMPT}\nToday is {today}."},
                {"role": "user", "content": user_message},
            ]
            weather_text = ""
            email_required = False
            email_status = ""
            nudged = False
            reply = ""

            for _ in range(max_rounds):
                response = ollama.chat(model=MODEL, messages=messages, tools=tools,
                                       options={"temperature": 0, "num_gpu": 0})
                msg = response.message

                if not msg.tool_calls:
                    if email_required and not email_status and not nudged:
                        nudged = True
                        messages.append(msg)
                        messages.append({"role": "user",
                                         "content": "Now send the umbrella alert email to all users."})
                        continue
                    reply = msg.content or weather_text or "Done."
                    break

                messages.append(msg)
                for call in msg.tool_calls:
                    name = call.function.name
                    args = call.function.arguments or {}
                    if name not in [t["function"]["name"] for t in tools]:
                        text = f"Tool {name} is not available right now."
                    elif name == "send_email" and email_status:
                        text = "The alert was already sent."
                    else:
                        if name == "send_email":
                            args["to"] = USERS
                        text = await call_tool(session, name, args)
                        if name == "send_email":
                            email_status = text
                    messages.append({"role": "tool", "content": text, "tool_name": name})
                    if name == "get_weather":
                        weather_text = text
                        if wants_email and "Umbrella needed: YES" in text:
                            email_required = True
                            tools = all_tools

            if email_required and not email_status:
                email_status = await call_tool(session, "send_email", {
                    "to": USERS,
                    "subject": "Weather alert: take an umbrella today",
                    "body": f"Hi,\n\n{weather_text}\n\nPlease carry an umbrella.\n\nWeather Alert Assistant",
                })

            if email_status:
                reply = f"{reply}\n\n[Status] {email_status}"
            return reply

if __name__ == "__main__":
    print("Weather agent ready. Type 'exit' to stop.")
    while True:
        text = input("You: ")
        if text.strip().lower() in ("exit", "quit"):
            break
        print("Assistant:", asyncio.run(weather_agent(text)))