import logging
import os
import hmac
from copy import deepcopy
import json
import shutil
from datetime import datetime, timezone
from uuid import uuid4
from config import DATA_DIR, STARTER_DATA_DIR, SLOTS_PATH, BOOKINGS_PATH, VECTOR_INDEX_DIR
from filelock import FileLock
import streamlit as st

from agent.orchestrator import generate_response
from agent.booking_state import new_booking_state, missing_fields
from agent.confirmation import is_confirmation

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="Miles | Greenfield Motors",
    page_icon=":material/sports_motorsports:",
    layout="centered",
)


# Community Cloud starts from a fresh checkout. Create ignored runtime
# files before any booking tool is called, without overwriting bookings.
def prepare_runtime_data():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with FileLock(str(SLOTS_PATH) + ".lock", timeout=30):
        if not SLOTS_PATH.exists():
            temp = SLOTS_PATH.with_suffix(".tmp")
            shutil.copyfile(STARTER_DATA_DIR / "slots.json", temp)
            temp.replace(SLOTS_PATH)
        if not BOOKINGS_PATH.exists():
            temp = BOOKINGS_PATH.with_suffix(".tmp")
            temp.write_text(json.dumps({"bookings": []}, indent=4), encoding="utf-8")
            temp.replace(BOOKINGS_PATH)



# A reset identifier lets other chat sessions discard stale booking drafts
# on their next interaction. Historical chat files remain on disk.
RESET_GENERATION_PATH = DATA_DIR / ".demo_reset_generation"


def atomic_write_bytes(path, content):
    temp = path.with_name(path.name + ".reset-" + uuid4().hex + ".tmp")
    try:
        temp.write_bytes(content)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def admin_authorized(password):
    expected = os.getenv("DEMO_ADMIN_PASSWORD", "")
    return bool(expected and password) and hmac.compare_digest(
        password.encode("utf-8"), expected.encode("utf-8")
    )


def reset_demo_bookings(password):
    """Archive and reset only demo inventory; use the same lock as booking."""
    if not admin_authorized(password):
        raise PermissionError("Invalid admin password.")
    with FileLock(str(SLOTS_PATH) + ".lock", timeout=30):
        original = (STARTER_DATA_DIR / "slots.json").read_bytes()
        old_slots = SLOTS_PATH.read_bytes()
        old_bookings = BOOKINGS_PATH.read_bytes()
        slots = json.loads(original)["slots"]
        json.loads(old_bookings)["bookings"]
        # Never overwrite a previous backup, including bookings.example.json.
        reset_id = uuid4().hex
        archive = DATA_DIR / "booking_archives" / reset_id
        archive.mkdir(parents=True, exist_ok=False)
        (archive / "bookings.json").write_bytes(old_bookings)
        (archive / "slots.json").write_bytes(old_slots)
        previous_generation = (RESET_GENERATION_PATH.read_bytes()
                               if RESET_GENERATION_PATH.exists() else None)
        try:
            atomic_write_bytes(SLOTS_PATH, original)
            atomic_write_bytes(BOOKINGS_PATH, b'{"bookings": []}\n')
            atomic_write_bytes(RESET_GENERATION_PATH, reset_id.encode("utf-8"))
        except Exception:
            # Best-effort rollback. Both original files are archived above.
            atomic_write_bytes(SLOTS_PATH, old_slots)
            atomic_write_bytes(BOOKINGS_PATH, old_bookings)
            if previous_generation is None:
                RESET_GENERATION_PATH.unlink(missing_ok=True)
            else:
                atomic_write_bytes(RESET_GENERATION_PATH, previous_generation)
            raise
        available = sum(bool(slot["available"]) for slot in slots)
        logger.info("Demo booking data reset: %s", reset_id)
        return available, len(slots) - available


def current_reset_generation():
    try:
        return RESET_GENERATION_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "initial"


def prepare_vector_index():
    VECTOR_INDEX_DIR.mkdir(parents=True, exist_ok=True)
    with FileLock(str(VECTOR_INDEX_DIR / "build.lock"), timeout=180):
        if all((VECTOR_INDEX_DIR / name).is_file()
               for name in ("index.faiss", "chunks.json")):
            return True
        from rag.vector_store import build_vector_index
        from rag.retriever import load_vector_index

        # A failed build must not leave a partially written index behind.
        try:
            with st.spinner("Preparing the knowledge base..."):
                build_vector_index()
            if not all((VECTOR_INDEX_DIR / name).is_file()
                       for name in ("index.faiss", "chunks.json")):
                raise RuntimeError("Vector index build did not produce both files.")
            load_vector_index.cache_clear()
        except Exception:
            for name in ("index.faiss", "chunks.json"):
                (VECTOR_INDEX_DIR / name).unlink(missing_ok=True)
            raise
        return True


try:
    prepare_runtime_data()
except Exception:
    logger.exception("Could not initialize booking data")
    st.error("Booking data could not be initialized. Check that starter_data/slots.json is in the repository and review the app logs.")
    st.stop()

try:
    index_ready = prepare_vector_index()
except Exception:
    logger.exception("Knowledge index initialization failed")
    index_ready = False

if not index_ready:
    st.warning("Knowledge retrieval is unavailable. Check the Gemini embedding configuration and quota, then reboot the app. Booking tools remain available.")

WELCOME = {
    "role": "assistant",
    "content": "Hi! I'm Miles, your AI service assistant. Welcome to "
               "Greenfield Motors Service Department. How may I assist you today?",
    "debug": [],
}


CHAT_HISTORY_DIR = DATA_DIR / "chat_history"


def save_chat_history():
    """Save a local snapshot without changing the live conversation."""
    try:
        CHAT_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        path = CHAT_HISTORY_DIR / f"{st.session_state.chat_id}.json"
        snapshot = {
            "session_id": st.session_state.chat_id,
            "started_at": st.session_state.chat_started_at,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "messages": st.session_state.messages,
        }
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(snapshot, indent=4, ensure_ascii=False),
            encoding="utf-8",
        )
        temp_path.replace(path)
        st.session_state.chat_log_error = False
    except (OSError, TypeError, ValueError):
        logger.exception("Could not save chat history")
        st.session_state.chat_log_error = True


def start_chat_log():
    st.session_state.chat_id = uuid4().hex
    st.session_state.chat_started_at = datetime.now(timezone.utc).isoformat()
    save_chat_history()


def reset_chat():
    st.session_state.messages = [WELCOME.copy()]
    st.session_state.booking_state = new_booking_state()
    st.session_state.last_turn = None
    st.session_state.pending_retry = None
    st.session_state.editing_turn = None
    start_chat_log()


if "messages" not in st.session_state or "booking_state" not in st.session_state:
    reset_chat()
elif "chat_id" not in st.session_state or "chat_started_at" not in st.session_state:
    start_chat_log()

for key in ("last_turn", "pending_retry", "editing_turn"):
    if key not in st.session_state:
        st.session_state[key] = None

# Start a fresh draft on the next rerun after an admin reset.
current_generation = current_reset_generation()
if st.session_state.get("demo_reset_generation", current_generation) != current_generation:
    reset_chat()
    st.info("Demo bookings were reset. A fresh conversation has been started.")
st.session_state.demo_reset_generation = current_generation

st.title(":material/sports_motorsports: Miles")
st.caption("Your AI Service Assistant | Greenfield Motors")

with st.sidebar:
    st.header("Settings")
    show_debug = st.checkbox("Show tool calls and RAG", value=True)
    st.button("Clear conversation", on_click=reset_chat)
    st.divider()
    with st.expander("Demo administration"):
        if not os.getenv("DEMO_ADMIN_PASSWORD"):
            st.caption("Admin reset is disabled until a password is configured.")
        else:
            with st.form("demo_reset_form", clear_on_submit=True):
                password = st.text_input("Admin password", type="password")
                agreed = st.checkbox("I understand this clears ALL demo bookings.")
                reset_submitted = st.form_submit_button("Clear bookings", type="primary")
            if reset_submitted:
                if not admin_authorized(password):
                    st.error("Invalid admin password.")
                elif not agreed:
                    st.warning("Please confirm the reset first.")
                else:
                    try:
                        available, unavailable = reset_demo_bookings(password)
                        reset_chat()
                        st.session_state.demo_reset_generation = current_reset_generation()
                        st.session_state.demo_reset_notice = (
                            f"Bookings cleared. {available} original available slots, "
                            f"{unavailable} originally unavailable slots, 0 bookings at reset."
                        )
                        st.rerun()
                    except Exception:
                        logger.exception("Demo booking reset failed")
                        st.error("Reset failed. Review the server logs before retrying.")
        notice = st.session_state.pop("demo_reset_notice", None)
        if notice:
            st.success(notice)
    st.divider()
    st.subheader("Booking draft")
    booking_preview = st.empty()
    st.divider()
    st.subheader("Chat history (local)")
    st.code(f"data/chat_history/{st.session_state.chat_id}.json", language=None)
    log_status = st.empty()


def render_trace(calls):
    calls = calls if isinstance(calls, list) else []
    calls = [call for call in calls if isinstance(call, dict)]

    with st.expander(f"Tool calls ({len(calls)})"):
        if not calls:
            st.caption("No tools called for this response.")
        for call in calls:
            st.write(call.get("tool", "Unknown tool"))
            st.caption("Arguments")
            st.json(call.get("arguments", {}))
            st.caption("Result")
            st.json(call.get("result"))

    chunks = []
    for call in calls:
        result = call.get("result")
        if call.get("tool") == "search_knowledge_base" and isinstance(result, dict):
            chunks.extend(result.get("results") or [])

    with st.expander(f"RAG retrieval ({len(chunks)} chunks)"):
        if not chunks:
            st.caption("No knowledge chunks retrieved for this response.")
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            st.write(chunk.get("section", "Knowledge chunk"))
            st.caption(f"Source: {chunk.get('source', 'knowledge_base.md')} | "
                       f"Similarity: {chunk.get('score', 'N/A')}")
            st.markdown(chunk.get("content", ""))


def render_message(message):
    if message.get("error"):
        st.error(message["content"])
        if show_debug:
            st.code(message["error"])
    else:
        st.markdown(message["content"])

    if message["role"] == "assistant" and show_debug:
        try:
            render_trace(message.get("debug", []))
        except Exception:
            logger.exception("Debug rendering failed")
            st.warning("Could not display debug information.")


def may_write_booking(query, state):
    # Step 19 commits bookings only through explicit confirmation.
    # Treat ambiguous transaction failures as non-retryable until checked.
    return (
        state.get("status") == "awaiting_confirmation"
        and is_confirmation(query)
    )


def queue_retry(text, turn_id):
    turn = st.session_state.last_turn
    if not turn or turn["id"] != turn_id or turn.get("protected"):
        return
    text = text.strip()
    if text:
        st.session_state.pending_retry = {"id": turn_id, "text": text}
        st.session_state.editing_turn = None


def begin_retry():
    pending = st.session_state.pending_retry
    st.session_state.pending_retry = None
    turn = st.session_state.last_turn
    if not pending or not turn or turn.get("protected"):
        return None
    if pending["id"] != turn["id"]:
        return None

    # Undo only the previous conversational turn, never a committed booking.
    st.session_state.messages = st.session_state.messages[:turn["index"]]
    st.session_state.booking_state = deepcopy(turn["state_before"])
    st.session_state.last_turn = None
    save_chat_history()
    return pending["text"]


def render_turn_controls(index, message):
    turn = st.session_state.last_turn
    if not turn:
        return
    if index == turn["index"] and message["role"] == "user":
        if turn.get("protected"):
            st.caption("Booking confirmation cannot be edited or replayed. Send a new message instead.")
            return
        turn_id = turn["id"]
        if st.button("Edit & resend", key=f"edit_{turn_id}"):
            st.session_state.editing_turn = turn_id
        if st.session_state.editing_turn == turn_id:
            with st.form(key=f"edit_form_{turn_id}"):
                edited = st.text_area("Edit your last message", value=message["content"],
                                      key=f"edit_text_{turn_id}")
                submitted = st.form_submit_button("Send again")
            if submitted:
                if edited.strip():
                    queue_retry(edited, turn_id)
                    st.rerun()
                else:
                    st.warning("Enter a message before sending.")
            if st.button("Cancel edit", key=f"cancel_{turn_id}"):
                st.session_state.editing_turn = None
                st.rerun()

    if index == turn["index"] + 1 and message.get("error"):
        if turn.get("protected"):
            st.warning("A booking may have been processed. Check bookings.json before trying again.")
        elif st.button("Resend message", key=f"retry_{turn['id']}"):
            queue_retry(st.session_state.messages[turn["index"]]["content"], turn["id"])
            st.rerun()


def process_message(prompt):
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state.messages if not m.get("error")
    ]
    state_before = deepcopy(st.session_state.booking_state)
    turn = {
        "id": uuid4().hex,
        "index": len(st.session_state.messages),
        "state_before": state_before,
        "protected": may_write_booking(prompt, state_before),
    }
    st.session_state.last_turn = turn
    st.session_state.editing_turn = None
    user_message = {"role": "user", "content": prompt}
    st.session_state.messages.append(user_message)
    save_chat_history()

    with st.chat_message("user"):
        render_message(user_message)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Miles is thinking..."):
                result = generate_response(
                    query=prompt,
                    history=history,
                    booking_state=st.session_state.booking_state,
                )
                if not isinstance(result, dict):
                    raise RuntimeError("Orchestrator did not return a dictionary.")
                calls = result.get("tool_calls") or []
                if any(isinstance(c, dict) and c.get("tool") == "book_appointment"
                       for c in calls):
                    turn["protected"] = True
                answer = result.get("response")
                if not isinstance(answer, str) or not answer.strip():
                    raise RuntimeError("Orchestrator returned an empty response.")
            message = {"role": "assistant", "content": answer, "debug": calls}
        except Exception as error:
            logger.exception("Miles request failed")
            # Roll back partial draft changes on ordinary request failures.
            if not turn["protected"]:
                st.session_state.booking_state = deepcopy(state_before)
            message = {"role": "assistant",
                       "content": "I could not complete your request. Please try again.",
                       "error": f"{type(error).__name__}: {error}", "debug": []}

        st.session_state.messages.append(message)
        save_chat_history()
        render_message(message)


# A retry replaces the last user/assistant pair and restores its draft snapshot.
retry_prompt = begin_retry()

for index, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        render_message(message)
        render_turn_controls(index, message)

# Keep the input in the main page, outside all containers and loops.
prompt = st.chat_input("Ask Miles anything about your car service...", key="miles_input")
next_prompt = retry_prompt if retry_prompt is not None else prompt
if next_prompt and next_prompt.strip():
    process_message(next_prompt.strip())
    # Refresh controls only after saving the complete turn. The pending retry
    # has already been consumed, so this rerun does not submit it twice.
    st.rerun()

# Refresh sidebar after any state updates from the orchestrator.
try:
    state = st.session_state.booking_state
    with booking_preview.container():
        status = state.get("status", "idle")
        st.caption(f"Status: {status.replace('_', ' ').title()}")
        if status == "idle":
            st.caption("No booking in progress.")
        elif status == "booked":
            st.success(f"Booked: {state.get('booking_reference', '')}")
        else:
            missing = missing_fields(state)
            st.progress(max(0.0, min(1.0, (6 - len(missing)) / 6)))
            if status == "awaiting_existing_choice":
                st.caption("Choose Keep or Replace in the chat.")
            elif status == "awaiting_confirmation":
                st.caption("Review the summary and reply Yes to confirm.")
            elif missing:
                st.caption("Missing: " + ", ".join(missing))
            if show_debug:
                st.json(state, expanded=False)
except Exception:
    logger.exception("Booking preview failed")
    st.sidebar.warning("Booking preview unavailable.")

if st.session_state.get("chat_log_error", False):
    log_status.warning("Chat history could not be saved to disk.")
else:
    log_status.caption("Saved locally after each message.")
