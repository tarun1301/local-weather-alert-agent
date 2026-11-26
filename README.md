# Local Weather Alert Agent

An AI assistant that handles weather alerts and Google Calendar events. It checks the forecast and emails people a reminder to carry an umbrella when rain or high heat is expected, creates calendar events with invites, and checks the weather for upcoming events so participants can be alerted in advance. The model runs locally through Ollama, and its tools are provided through MCP (Model Context Protocol) servers.

## How it works

Every request first goes to a router, which sends it to the right part of the assistant:

- **Weather requests**, such as "Check today's weather in Chennai and alert the users if needed", go to the weather agent. It gets the forecast from Open-Meteo and, if an umbrella is needed and an alert was requested, emails the addresses in `users.json` through Gmail.
- **Calendar requests**, such as "Schedule a meeting called Team lunch tomorrow at 1 PM in Chennai with someone@gmail.com", go to the calendar agent. It creates the event in Google Calendar and Google sends the invites. If the date, time or email is missing, it asks for it.
- **Weather for events**, such as "Check the weather for my upcoming meetings", reads the next 7 days of events, checks the forecast for each event's city and date, and emails the participants of any event where rain or high heat is expected.

The model is Qwen 2.5 7B running on Ollama. During testing it was not always reliable with dates or with deciding when to send emails, so those decisions are handled in the code: dates come from a generated date list, emails are only sent when the forecast calls for it, and the user must confirm before any event is created or any event alert is sent.

## Project files

| File | Description |
| --- | --- |
| `main.py` | Main app with the router, calendar agent and event weather check |
| `weather_agent.py` | Weather agent |
| `weather_email_server.py` | MCP server with the weather and email tools |
| `calendar_server.py` | MCP server with the calendar tools |
| `gmail_auth.py` | One-time Google sign-in for Gmail and Calendar |
| `users.json` | Email addresses that receive weather alerts |
| `requirements.txt` | Python dependencies |

## Setup

1. Install Ollama from ollama.com and run `ollama pull qwen2.5:7b`
2. Install the dependencies with `pip install -r requirements.txt`
3. In Google Cloud Console, create a project, enable the Gmail API and the Google Calendar API, configure the OAuth consent screen with your account as a test user, and create a Desktop app OAuth client. Download the JSON file and save it in the project folder as `credentials.json`
4. Run `python gmail_auth.py` once to sign in. This creates `token.json`
5. Add the recipient email addresses for weather alerts to `users.json`

## Usage

Run `python main.py` and enter a request, for example:

- `What's the weather tomorrow in Chennai?`
- `Check today's weather in Chennai and alert the users if needed`
- `Schedule a meeting called Team lunch tomorrow at 1 PM in Chennai with someone@gmail.com`
- `What events do I have this week?`
- `Check the weather for my upcoming meetings`

Type `exit` to stop.

## Notes

- `credentials.json` and `token.json` contain login details and are excluded through `.gitignore`.
- Events need a city as their location for the weather check. Events without one are skipped.
- Each message is handled on its own, so a follow-up answer should include the full request.
- The model is set to run on the CPU (`num_gpu: 0`) to avoid a GPU driver issue. On systems with a working GPU setup, this setting can be removed for faster responses.
