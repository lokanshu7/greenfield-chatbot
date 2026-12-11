import json
import logging
import os
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

import requests

from config import TIMEZONE
from agent.prompts import SYSTEM_PROMPT
from agent.booking_state import new_booking_state, update_booking_details
from agent.confirmation import confirm_booking, show_summary
from services.business_rules import SERVICE_CATALOGUE
from tools.handlers import TOOL_HANDLERS

logger = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 5

MOONSHOT_API_KEY = os.getenv("MOONSHOT_API_KEY")
MOONSHOT_MODEL = os.getenv("MOONSHOT_MODEL")
LLM_STREAM_URL = os.getenv("LLM_STREAM_URL", "https://api.moonshot.ai/v1/chat/completions").rstrip("/")
if not LLM_STREAM_URL.endswith("/chat/completions"):
    LLM_STREAM_URL += "/chat/completions"

SERVICE_SCHEMA = {
    "type": "array",
    "items": {"type": "string", "enum": list(SERVICE_CATALOGUE)},
    "description": "Requested service IDs. Empty list if unknown."
}
DATE = {"type": "string", "description": "YYYY-MM-DD"}
TIME = {"type": "string", "description": "24-hour HH:MM"}
PERIOD = {"type": "string", "enum": ["morning", "afternoon", "evening"]}
STRING = {"type": "string"}
BOOLEAN = {"type": "boolean"}


def define_tool(name, description, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required
            }
        }
    }


TOOLS = [
    define_tool("search_knowledge_base", "Retrieve dealership facts and policies.",
                {"query": STRING}, ["query"]),
    define_tool("check_availability", "Check slots for requested dates and times.",
                {"services": SERVICE_SCHEMA, "date": DATE, "time": TIME,
                 "time_preference": PERIOD}, ["services"]),
    define_tool("recommend_next_available_slots", "Recommend up to three eligible upcoming slots.",
                {"services": SERVICE_SCHEMA, "preferred_date": DATE,
                 "preferred_time": TIME, "time_preference": PERIOD}, ["services"]),
    define_tool("update_booking_details", "Update customer-provided draft details. Never books an appointment.",
                {"customer_name": STRING, "phone_number": STRING,
                 "car_make": STRING, "car_model": STRING, "services": SERVICE_SCHEMA,
                 "slot_id": STRING, "clear_slot": BOOLEAN, "reset": BOOLEAN}, [])
]


def call_moonshot(messages):
    if not MOONSHOT_API_KEY or not MOONSHOT_MODEL:
        raise ValueError("Set MOONSHOT_API_KEY and MOONSHOT_MODEL in .env")

    response = requests.post(
        LLM_STREAM_URL,
        headers={"Authorization": f"Bearer {MOONSHOT_API_KEY}"},
        json={"model": MOONSHOT_MODEL, "messages": messages,
              "tools": TOOLS, "stream": False},
        timeout=120
    )
    response.raise_for_status()
    payload = response.json()
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0].get("message"), dict):
        raise RuntimeError("Moonshot returned an invalid response.")
    return choices[0]["message"]


def generate_response(query: str, history: list,
                      booking_state: Optional[dict] = None) -> dict:
    if booking_state is None:
        booking_state = new_booking_state()

    confirmed = confirm_booking(query, booking_state)
    if confirmed is not None:
        return confirmed
