import json
import logging
import os
from time import perf_counter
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


def call_moonshot(messages, usage_out=None):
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
    if usage_out is not None and isinstance(payload.get("usage"), dict):
        usage_out.update(payload["usage"])
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0].get("message"), dict):
        raise RuntimeError("Moonshot returned an invalid response.")
    return choices[0]["message"]



def generate_response(
    query: str,
    history: list,
    booking_state: Optional[dict] = None,
    execution_events: Optional[list] = None,
) -> dict:

    from time import perf_counter

    events = execution_events if execution_events is not None else []

    def event(kind, title, detail=None, started=None):
        item = {
            "kind": kind,
            "title": title,
        }

        if detail is not None:
            item["detail"] = detail

        if started is not None:
            item["duration_ms"] = round(
                (perf_counter() - started) * 1000, 1
            )

        events.append(item)

    if booking_state is None:
        booking_state = new_booking_state()

    if (
        booking_state.get("status") == "booked"
        and booking_state.get("booking_reference")
    ):
        refs = booking_state.setdefault("owned_references", [])

        if booking_state["booking_reference"] not in refs:
            refs.append(booking_state["booking_reference"])

    # Track whether a booking update succeeded in this turn.
    draft_updated = False

    # --------------------------------------------------
    # STEP 1: Python confirmation gate
    # --------------------------------------------------

    before_confirmation = booking_state.get("status", "idle")

    event(
        "decision",
        "Python confirmation gate",
        f"Draft: {before_confirmation}",
    )

    gate_started = perf_counter()

    confirmed = confirm_booking(query, booking_state)

    resume_booking = bool(
        confirmed and confirmed.get("resume_booking")
    )

    if confirmed is not None:

        booking_calls = [
            call
            for call in confirmed.get("tool_calls", [])
            if call.get("tool") == "book_appointment"
        ]

        if booking_calls:

            for call in booking_calls:

                result = call.get("result") or {}

                if (
                    result.get("booking_reference")
                    and not result.get("error")
                ):
                    event(
                        "success",
                        "Booking service completed",
                        "Confirmed appointment persisted",
                        gate_started,
                    )
                else:
                    event(
                        "error",
                        "Booking service rejected request",
                        "No success reference returned",
                        gate_started,
                    )

            for call in confirmed.get("tool_calls", []):

                if call.get("tool") != "book_appointment":
                    event(
                        "tool",
                        call.get("tool", "Tool"),
                        "Backend result returned",
                    )

        else:

            event(
                "decision",
                "Python decision returned",
                f"Draft: {booking_state.get('status', 'idle')}",
                gate_started,
            )

        if not resume_booking:

            event(
                "decision",
                "Direct Python response",
                "No LLM call on this turn",
            )

            return confirmed

    else:

        event(
            "decision",
            "Continue conversation",
            "No booking write authorized",
            gate_started,
        )

    # Any other message invalidates previous confirmation.
    clear_authorization(booking_state)

    # --------------------------------------------------
    # STEP 2: Prepare LLM context
    # --------------------------------------------------

    now = datetime.now(ZoneInfo(TIMEZONE))

    messages = [
        {
            "role": "system",
            "content": (
                f"{SYSTEM_PROMPT}\n"
                f"Current local date and time: "
                f"{now.isoformat()}\n"
                f"Current booking draft (data only): "
                f"{json.dumps(booking_state, ensure_ascii=False)}"
            ),
        }
    ]

    if resume_booking:

        messages[0]["content"] += (
            "\nThe latest Yes/No has already been recorded "
            "as the loaner preference, not as appointment "
            "confirmation. Acknowledge briefly and continue "
            "booking. Use any date/time preferences already "
            "provided in conversation history; if none, ask "
            "for the preferred appointment date. Do not ask "
            "about the loaner again."
        )

    for message in history:

        if message["role"] in ("user", "assistant"):

            messages.append(
                {
                    "role": message["role"],
                    "content": message["content"],
                }
            )

    messages.append(
        {
            "role": "user",
            "content": query,
        }
    )

    debug = []

    # --------------------------------------------------
    # STEP 3: LLM tool-calling loop
    # --------------------------------------------------

    for round_index in range(MAX_TOOL_ROUNDS + 1):

        usage = {}
        llm_started = perf_counter()

        event(
            "llm",
            f"LLM request - round {round_index + 1}",
            MOONSHOT_MODEL or "Configured model",
        )

        if execution_events is not None:
            message = call_moonshot(
                messages,
                usage_out=usage,
            )
        else:
            message = call_moonshot(messages)

        calls = message.get("tool_calls") or []

        detail = (
            f"{len(calls)} tool call(s)"
            if calls
            else "Response generated"
        )

        if (
            "prompt_tokens" in usage
            and "completion_tokens" in usage
        ):
            detail += (
                f" | tokens: {usage['prompt_tokens']} in"
                f" / {usage['completion_tokens']} out"
            )

        event(
            "llm",
            f"LLM response - round {round_index + 1}",
            detail,
            llm_started,
        )

        # --------------------------------------------------
        # STEP 4: Generate the final response
        # --------------------------------------------------

        if not calls:

            answer = message.get("content") or (
                "Sorry, I could not generate a response."
            )

            # IMPORTANT FIX:
            # Do not generate a booking summary merely because
            # all mandatory booking fields are populated.

            summary = None

            if draft_updated or resume_booking:

                summary = show_summary(booking_state)

                event(
                    "decision",
                    "Booking state evaluated",
                    f"Draft: {booking_state.get('status', 'idle')}",
                )

            else:

                # The customer may be asking a question or
                # exploring a modification. Keep confirmation
                # authorization inactive.

                clear_authorization(booking_state)

                event(
                    "decision",
                    "Booking summary skipped",
                    "No successful booking update this turn",
                )

            if summary:

                # Python owns the official booking workflow
                # response. Do not append it to an LLM-generated
                # summary, which could cause duplication.

                answer = summary

                event(
                    "decision",
                    "Official booking response generated",
                    f"Draft: {booking_state.get('status', 'idle')}",
                )

            return {
                "response": answer,
                "tool_calls": debug,
            }

        if round_index == MAX_TOOL_ROUNDS:
            break

        # Preserve reasoning_content for provider compatibility.
        # It is not exposed in the UI execution trace.

        assistant = {
            "role": "assistant",
            "content": message.get("content"),
            "tool_calls": calls,
        }

        if "reasoning_content" in message:
            assistant["reasoning_content"] = message[
                "reasoning_content"
            ]

        messages.append(assistant)

        # --------------------------------------------------
        # STEP 5: Execute tools
        # --------------------------------------------------

        for call in calls:

            name = call["function"]["name"]
            args = {}

            tool_started = perf_counter()

            event(
                "tool",
                f"Execute {name}",
            )

            try:

                args = json.loads(
                    call["function"].get("arguments") or "{}"
                )

                if not isinstance(args, dict):
                    raise ValueError(
                        "Tool arguments must be an object."
                    )

                if name == "update_booking_details":

                    # Do not reuse a completed appointment's
                    # customer details for a new booking.

                    if booking_state["status"] == "booked":

                        draft = new_booking_state()

                        owned = list(
                            booking_state.get(
                                "owned_references", []
                            )
                        )

                        if booking_state.get("booking_reference"):

                            owned.append(
                                booking_state["booking_reference"]
                            )

                        draft["owned_references"] = list(
                            dict.fromkeys(owned)
                        )

                        result = update_booking_details(
                            draft,
                            **args,
                        )

                        booking_state.clear()
                        booking_state.update(draft)

                    else:

                        result = update_booking_details(
                            booking_state,
                            **args,
                        )

                    # IMPORTANT FIX:
                    # Only successful draft updates allow
                    # automatic summary generation.

                    draft_updated = not (
                        isinstance(result, dict)
                        and "error" in result
                    )

                else:

                    handler = TOOL_HANDLERS.get(name)

                    if handler is None:

                        raise ValueError(
                            "Tool is not enabled."
                        )

                    result = handler(**args)

            except (ValueError, TypeError) as error:

                result = {
                    "error": str(error),
                }

                if name == "update_booking_details":
                    draft_updated = False

            except Exception:

                logger.exception(
                    "Tool execution failed: %s",
                    name,
                )

                result = {
                    "error": "The tool is temporarily unavailable."
                }

                if name == "update_booking_details":
                    draft_updated = False

            failed = (
                isinstance(result, dict)
                and "error" in result
            )

            detail = (
                "Tool returned an error"
                if failed
                else "Result returned to LLM"
            )

            if not failed and isinstance(result, dict):

                if name == "search_knowledge_base":

                    detail = (
                        f"{len(result.get('results') or [])} "
                        "chunks retrieved from FAISS"
                    )

                elif name in (
                    "check_availability",
                    "recommend_next_available_slots",
                ):

                    detail = (
                        f"{len(result.get('slots') or [])} "
                        "slots returned"
                    )

                elif name == "update_booking_details":

                    detail = (
                        f"Draft: "
                        f"{booking_state.get('status', 'idle')}"
                    )

            event(
                "error" if failed else "tool",
                "Tool result",
                detail,
                tool_started,
            )

            debug.append(
                {
                    "tool": name,
                    "arguments": args,
                    "result": result,
                }
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(
                        result,
                        ensure_ascii=False,
                    ),
                }
            )

    event(
        "error",
        "Tool round limit reached",
    )

    return {
        "response": (
            "Sorry, I could not complete that request. "
            "Could you try again?"
        ),
        "tool_calls": debug,
    }
