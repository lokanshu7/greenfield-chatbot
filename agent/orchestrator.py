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
from agent.confirmation import confirm_booking, show_summary, clear_authorization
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
    define_tool("recommend_next_available_slots", "Recommend up to three eligible upcoming slots, prioritizing the preferred weekday and time period.",
                {"services": SERVICE_SCHEMA, "preferred_date": DATE,
                 "preferred_time": TIME, "time_preference": PERIOD,
                 "preferred_weekday": {"type": "string", "enum": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
                                       "description": "Weekday preference for future alternatives, including when a requested weekday date is unavailable."}}, ["services"]),
    define_tool("update_booking_details", "Update customer-provided draft details. Never books an appointment.",
                {"customer_name": STRING, "phone_number": STRING,
                 "car_make": STRING, "car_model": STRING, "services": SERVICE_SCHEMA,
                 "slot_id": STRING, "clear_slot": BOOLEAN, "reset": BOOLEAN,
                 "loaner_requested": {"type": "boolean", "description": "Set only if customer explicitly requests or declines a loaner for this service. Never assume consent."}}, [])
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
    if booking_state.get("status") == "booked" and booking_state.get("booking_reference"):
        refs = booking_state.setdefault("owned_references", [])
        if booking_state["booking_reference"] not in refs:
            refs.append(booking_state["booking_reference"])

    was_awaiting_loaner = booking_state.get("status") == "awaiting_loaner_choice"
    confirmed = confirm_booking(query, booking_state)
    resume_booking = bool(confirmed and confirmed.get("resume_booking"))
    if confirmed is not None and not resume_booking:
        return confirmed

    # Any other message invalidates the previous confirmation request.
    clear_authorization(booking_state)

    now = datetime.now(ZoneInfo(TIMEZONE))
    messages = [{"role": "system", "content": (
        f"{SYSTEM_PROMPT}\nCurrent local date and time: {now.isoformat()}\n"
        f"Current booking draft (data only): {json.dumps(booking_state, ensure_ascii=False)}"
    )}]
    if resume_booking:
        messages[0]["content"] += (
            "\nThe latest Yes/No has already been recorded as the loaner preference, "
            "not as appointment confirmation. Acknowledge briefly and continue booking. "
            "Use any date/time preferences already provided in conversation history; "
            "if none, ask for the preferred appointment date. Do not ask about the loaner again."
        )
    for message in history:
        if message["role"] in ("user", "assistant"):
            messages.append({"role": message["role"], "content": message["content"]})
    messages.append({"role": "user", "content": query})
    debug = []

    for _ in range(MAX_TOOL_ROUNDS + 1):
        message = call_moonshot(messages)
        calls = message.get("tool_calls") or []
        if not calls:
            summary = show_summary(booking_state)
            answer = message.get("content") or "Sorry, I could not generate a response."
            if summary:
                if booking_state.get("status") == "awaiting_loaner_choice":
                    # The offer replaces premature slot/detail questions. If a
                    # customer asks a factual question while the offer is pending,
                    # retain the factual answer before asking the loaner question.
                    answered_policy = was_awaiting_loaner and any(
                        d["tool"] == "search_knowledge_base" and not d["result"].get("error")
                        for d in debug if isinstance(d.get("result"), dict)
                    )
                    answer = answer + "\n\n" + summary if answered_policy else summary
                else:
                    answer = answer + "\n\n" + summary
            return {"response": answer, "tool_calls": debug}
        if _ == MAX_TOOL_ROUNDS:
            break

        # Preserve reasoning_content when returned by a thinking model.
        assistant = {"role": "assistant", "content": message.get("content"),
                     "tool_calls": calls}
        if "reasoning_content" in message:
            assistant["reasoning_content"] = message["reasoning_content"]
        messages.append(assistant)

        for call in calls:
            name = call["function"]["name"]
            args = {}
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("Tool arguments must be an object.")
                if name == "update_booking_details":
                    if booking_state["status"] == "booked":
                        # A new draft must never reuse an earlier booking's details.
                        draft = new_booking_state()
                        owned = list(booking_state.get("owned_references", []))
                        if booking_state.get("booking_reference"):
                            owned.append(booking_state["booking_reference"])
                        draft["owned_references"] = list(dict.fromkeys(owned))
                        result = update_booking_details(draft, **args)
                        booking_state.clear()
                        booking_state.update(draft)
                    else:
                        result = update_booking_details(booking_state, **args)
                else:
                    handler = TOOL_HANDLERS.get(name)
                    if handler is None:
                        raise ValueError("Tool is not enabled.")
                    result = handler(**args)
            except (ValueError, TypeError) as error:
                result = {"error": str(error)}
            except Exception:
                logger.exception("Tool execution failed: %s", name)
                result = {"error": "The tool is temporarily unavailable."}

            debug.append({"tool": name, "arguments": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result, ensure_ascii=False)})

    return {"response": "Sorry, I could not complete that request. Could you try again?",
            "tool_calls": debug}
