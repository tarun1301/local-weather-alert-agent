import base64
import json
import os
import urllib.parse
import urllib.request
from email.message import EmailMessage
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("weather-email")
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(HERE, "token.json")

WEATHER_CODES = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
                 45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
                 61: "light rain", 63: "rain", 65: "heavy rain", 80: "rain showers",
                 81: "rain showers", 82: "heavy rain showers", 95: "thunderstorm",
                 96: "thunderstorm with hail", 99: "thunderstorm with hail"}

def _get_json(url, params):
    full = url + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(full, timeout=20) as r:
        return json.loads(r.read().decode())

def _gmail():
    creds = Credentials.from_authorized_user_file(TOKEN)
    if not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN, "w") as f:
            f.write(creds.to_json())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)

@mcp.tool()
def get_weather(city: str, day: str = "today", date: str = "") -> str:
    """Get the weather forecast for a city for 'today' or 'tomorrow', or for a specific
    date in YYYY-MM-DD format within the next 14 days, and whether people need an umbrella
    (rain or strong sun)."""
    geo = _get_json("https://geocoding-api.open-meteo.com/v1/search", {"name": city, "count": 1})
    if not geo.get("results"):
        return f"Could not find a city named {city}."
    place = geo["results"][0]
    data = _get_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": place["latitude"], "longitude": place["longitude"],
        "daily": "weather_code,temperature_2m_max,precipitation_probability_max,precipitation_sum,uv_index_max",
        "timezone": "auto", "forecast_days": 16})
    d = data["daily"]
    if date:
        if date not in d["time"]:
            return f"No forecast available for {place['name']} on {date}."
        i = d["time"].index(date)
    else:
        i = 1 if day.lower().startswith("tom") else 0
    code = d["weather_code"][i]
    tmax = d["temperature_2m_max"][i]
    rain_prob = d["precipitation_probability_max"][i] or 0
    rain_mm = d["precipitation_sum"][i] or 0
    uv = d["uv_index_max"][i] or 0
    reasons = []
    if rain_prob >= 50 or rain_mm >= 1:
        reasons.append(f"rain is likely ({rain_prob}% chance, {rain_mm} mm)")
    if tmax >= 35:
        reasons.append(f"it will be very hot and sunny ({tmax} C)")
    verdict = ("Umbrella needed: YES, because " + " and ".join(reasons)) if reasons else "Umbrella needed: NO"
    desc = WEATHER_CODES.get(code, f"weather code {code}")
    return (f"{place['name']}, {place.get('country', '')} on {d['time'][i]}: {desc}, "
            f"max {tmax} C, rain chance {rain_prob}%, rain {rain_mm} mm, UV index {uv}. {verdict}.")

@mcp.tool()
def send_email(to: list[str], subject: str, body: str) -> str:
    """Send an email through Gmail to one or more recipients."""
    try:
        msg = EmailMessage()
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        sent = _gmail().users().messages().send(userId="me", body={"raw": raw}).execute()
        return f"Email '{subject}' sent to {', '.join(to)} (Gmail id {sent['id']})"
    except Exception as e:
        return f"Failed to send email: {e}"

if __name__ == "__main__":
    mcp.run()