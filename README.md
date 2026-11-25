# Local Weather Alert Agent

An AI agent that checks the weather forecast for a city and emails users a reminder to carry an umbrella when rain or high heat is expected. The model runs locally through Ollama, and its tools are provided through an MCP (Model Context Protocol) server.

## How it works

The user sends a request such as "Check today's weather in Chennai and alert the users if needed".

The agent, running Qwen 2.5 7B on Ollama, calls the weather tool on the MCP server. This tool gets the forecast from Open-Meteo, a free weather API, and marks an umbrella as needed when there is a high chance of rain or the temperature is expected to go above 35°C.

If an umbrella is needed and the user asked for an alert, an email is sent through the Gmail API to the addresses in `users.json`. If the weather is fine, no email is sent.

During testing, the 7B model was not always consistent about when to send an email. To keep alerts accurate, the decision to send is handled in the code rather than left to the model.

## Project files

| File | Description |
| --- | --- |
| `weather_agent.py` | Main script that runs the agent |
| `weather_email_server.py` | MCP server with the weather and email tools |
| `gmail_auth.py` | One-time Gmail sign-in |
| `users.json` | Email addresses that receive alerts |
| `requirements.txt` | Python dependencies |

## Setup

1. Install Ollama from ollama.com and run `ollama pull qwen2.5:7b`
2. Install the dependencies with `pip install -r requirements.txt`
3. In Google Cloud Console, create a project, enable the Gmail API, configure the OAuth consent screen with your account as a test user, and create a Desktop app OAuth client. Download the JSON file and save it in the project folder as `credentials.json`
4. Run `python gmail_auth.py` once to sign in. This creates `token.json`
5. Add the recipient email addresses to `users.json`

## Usage

Run `python weather_agent.py` and enter a request, for example:

- `What's the weather tomorrow in Chennai?`
- `Check today's weather in Chennai and alert the users if needed`

Type `exit` to stop.

## Notes

- `credentials.json` and `token.json` contain login details and are excluded through `.gitignore`.
- The model is set to run on the CPU (`num_gpu: 0`) to avoid a GPU driver issue. On systems with a working GPU setup, this setting can be removed for faster responses.
