import os

import requests
from dotenv import load_dotenv

load_dotenv()
r = requests.get(
    "https://api.the-odds-api.com/v4/sports",
    params={"apiKey": os.getenv("ODDS_API_KEY")},
    timeout=20,
)
print("Estado:", r.status_code)
for h in ("x-requests-remaining", "x-requests-used", "x-requests-last"):
    print(h, r.headers.get(h))