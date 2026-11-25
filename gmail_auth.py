import os
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.send",
          "https://www.googleapis.com/auth/calendar.events"]
HERE = os.path.dirname(os.path.abspath(__file__))

flow = InstalledAppFlow.from_client_secrets_file(os.path.join(HERE, "credentials.json"), SCOPES)
creds = flow.run_local_server(port=0)
with open(os.path.join(HERE, "token.json"), "w") as f:
    f.write(creds.to_json())
print("Signed in. token.json saved.")