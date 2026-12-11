import os
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

api_key = os.getenv("MOONSHOT_API_KEY", "").strip()

response = requests.get(
    "https://api.moonshot.ai/v1/models",
    headers={
        "Authorization": f"Bearer {api_key}"
    },
    timeout=30
)

print("Status:", response.status_code)
print("Configured model:", os.getenv("MOONSHOT_MODEL"))

if response.status_code == 200:
    print("\nAvailable models:")

    for model in response.json()["data"]:
        print(model["id"])
else:
    print(response.text)
    