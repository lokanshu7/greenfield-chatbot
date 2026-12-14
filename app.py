import logging
import os
import hmac
from copy import deepcopy
import json
import shutil
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

import graphviz
import streamlit as st
from filelock import FileLock
from config import DATA_DIR, STARTER_DATA_DIR, SLOTS_PATH, BOOKINGS_PATH, VECTOR_INDEX_DIR
from agent.orchestrator import generate_response
from agent.booking_state import new_booking_state, missing_fields
from agent.confirmation import is_confirmation
from agent.execution_flow import render_execution_flow

logger = logging.getLogger(__name__)
st.set_page_config(page_title="Miles | Greenfield Motors",
                   page_icon=":material/sports_motorsports:", layout="wide")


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
        password.encode("utf-8"), expected.encode("utf-8"))


def reset_demo_bookings(password):
    """Archive and reset demo inventory under the booking lock."""
    if not admin_authorized(password):
        raise PermissionError("Invalid admin password.")
    with FileLock(str(SLOTS_PATH) + ".lock", timeout=30):
        original = (STARTER_DATA_DIR / "slots.json").read_bytes()
        old_slots = SLOTS_PATH.read_bytes()
        old_bookings = BOOKINGS_PATH.read_bytes()
        slots = json.loads(original)["slots"]
        json.loads(old_bookings)["bookings"]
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
        temp_path.write_text(json.dumps(snapshot, indent=4, ensure_ascii=False), encoding="utf-8")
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

current_generation = current_reset_generation()
if st.session_state.get("demo_reset_generation", current_generation) != current_generation:
    reset_chat()
    st.info("Demo bookings were reset. A fresh conversation has been started.")
st.session_state.demo_reset_generation = current_generation

st.title(":material/sports_motorsports: Miles")
st.caption("Your AI Service Assistant | Greenfield Motors")

with st.sidebar:
    st.header("Settings")
    show_debug = st.toggle("Debug mode", value=False, key="debug_mode",
                           help="Show booking state, agent flow, tool calls and RAG retrieval.")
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
    booking_preview = None
    log_status = None
    if show_debug:
        st.divider()
        st.subheader("Booking State Monitor")
        booking_preview = st.empty()
        st.divider()
        st.subheader("Chat history (local)")
        st.code(f"data/chat_history/{st.session_state.chat_id}.json", language=None)
        log_status = st.empty()


def render_booking_state_flow(state):
    """Highlight the real current state on a conceptual booking lifecycle."""
    current = state.get("status", "idle")
    states = ["idle", "collecting_details", "awaiting_loaner_choice",
              "details_complete", "awaiting_existing_choice",
              "awaiting_confirmation", "booked"]
    graph = graphviz.Digraph()
    graph.attr(rankdir="TB", bgcolor="transparent", nodesep="0.15", ranksep="0.3")
    graph.attr("node", shape="box", style="rounded,filled", fontname="Arial", fontsize="10")
    graph.attr("edge", color="#9CA3AF", fontsize="9")
    for status in states:
        active = status == current
        graph.node(status, label=status.replace("_", " ").title(),
                   fillcolor="#DCFCE7" if active else "#F3F4F6",
                   color="#16A34A" if active else "#9CA3AF",
                   fontcolor="#166534" if active else "#374151",
                   penwidth="2.5" if active else "1")
    graph.edge("idle", "collecting_details")
    graph.edge("collecting_details", "details_complete")
    graph.edge("collecting_details", "awaiting_loaner_choice")
    graph.edge("details_complete", "awaiting_loaner_choice", constraint="false")
    graph.edge("awaiting_loaner_choice", "collecting_details", constraint="false")
    graph.edge("awaiting_loaner_choice", "details_complete")
    graph.edge("details_complete", "awaiting_existing_choice")
    graph.edge("details_complete", "awaiting_confirmation")
    graph.edge("awaiting_existing_choice", "awaiting_confirmation")
    graph.edge("awaiting_confirmation", "booked", label="Confirmed")
    graph.edge("awaiting_confirmation", "collecting_details", label="Changes",
               style="dashed", constraint="false")
    st.graphviz_chart(graph)
    st.caption("Typical lifecycle; green = actual current state.")


def render_trace(calls):
    calls = [c for c in calls if isinstance(c, dict)] if isinstance(calls, list) else []
    with st.expander(f"Tool calls ({len(calls)})", expanded=True):
        if not calls:
            st.caption("No tools called for this response.")
        for index, call in enumerate(calls, start=1):
            st.markdown(f"**{index}. {call.get('tool', 'Unknown tool')}**")
            st.caption("Arguments")
            st.json(call.get("arguments", {}), expanded=False)
            st.caption("Result")
            st.json(call.get("result"), expanded=False)
            st.divider()


def render_rag_retrieval(calls):
    chunks = []
    for call in calls or []:
        if not isinstance(call, dict):
            continue
        result = call.get("result")
        if call.get("tool") == "search_knowledge_base" and isinstance(result, dict):
            chunks.extend(result.get("results") or [])
    chunks = [c for c in chunks if isinstance(c, dict)]
    with st.expander(f"RAG retrieval ({len(chunks)} chunks)", expanded=True):
        if not chunks:
            st.caption("No knowledge chunks retrieved for this response.")
        for index, chunk in enumerate(chunks, start=1):
            st.markdown(f"**Chunk {index}: {chunk.get('section', 'Knowledge chunk')}**")
            st.caption(f"Source: {chunk.get('source', 'knowledge_base.md')}")
            st.caption(f"Similarity: {chunk.get('score', 'N/A')}")
            st.markdown(chunk.get("content", ""))
            st.divider()


def render_message(message):
    if message.get("error"):
        st.error(message["content"])
        if show_debug:
            st.code(message["error"])
    else:
        st.markdown(message["content"])
    if message["role"] != "assistant" or not show_debug:
        return
    calls = message.get("debug", []) or []
    events = message.get("execution_events", []) or []
    # The welcome message has no execution trace.
    if not calls and not events and not message.get("error"):
        return
    st.divider()
    flow_col, tools_col, rag_col = st.columns([1.2, 1, 1], gap="medium")
    for column, title, renderer, data in (
        (flow_col, "Agent Flow", render_execution_flow, events),
        (tools_col, "Tool Calls", render_trace, calls),
        (rag_col, "RAG Retrieval", render_rag_retrieval, calls),
    ):
        with column:
            st.markdown(f"**{title}**")
            try:
                if title == "Agent Flow" and not data:
                    st.caption("No execution flow recorded.")
                else:
                    renderer(data)
            except Exception:
                logger.exception("Debug rendering failed: %s", title)
                st.warning("Could not display this debug panel.")


def may_write_booking(query, state):
    return state.get("status") == "awaiting_confirmation" and is_confirmation(query)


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
            st.warning("A booking may have been processed. Verify the booking records before trying again.")
        elif st.button("Resend message", key=f"retry_{turn['id']}"):
            queue_retry(st.session_state.messages[turn["index"]]["content"], turn["id"])
            st.rerun()


def process_message(prompt):
    history = [{"role": m["role"], "content": m["content"]}
               for m in st.session_state.messages if not m.get("error")]
    state_before = deepcopy(st.session_state.booking_state)
    turn = {"id": uuid4().hex, "index": len(st.session_state.messages),
            "state_before": state_before, "protected": may_write_booking(prompt, state_before)}
    st.session_state.last_turn = turn
    st.session_state.editing_turn = None
    user_message = {"role": "user", "content": prompt}
    st.session_state.messages.append(user_message)
    save_chat_history()
    with st.chat_message("user"):
        render_message(user_message)
    with st.chat_message("assistant"):
        started = perf_counter()
        execution_events = [{"kind": "input", "title": "User message received"}]
        try:
            with st.spinner("Miles is thinking..."):
                result = generate_response(query=prompt, history=history,
                                           booking_state=st.session_state.booking_state,
                                           execution_events=execution_events)
                if not isinstance(result, dict):
                    raise RuntimeError("Orchestrator did not return a dictionary.")
                calls = result.get("tool_calls") or []
                if any(isinstance(c, dict) and c.get("tool") == "book_appointment" for c in calls):
                    turn["protected"] = True
                answer = result.get("response")
                if not isinstance(answer, str) or not answer.strip():
                    raise RuntimeError("Orchestrator returned an empty response.")
            message = {"role": "assistant", "content": answer, "debug": calls}
        except Exception as error:
            logger.exception("Miles request failed")
            if not turn["protected"]:
                st.session_state.booking_state = deepcopy(state_before)
            message = {"role": "assistant",
                       "content": "I could not complete your request. Please try again.",
                       "error": f"{type(error).__name__}: {error}", "debug": []}
        execution_events.append({
            "kind": "error" if message.get("error") else "success",
            "title": "Request failed" if message.get("error") else "Response ready",
            "detail": "Total request time",
            "duration_ms": round((perf_counter() - started) * 1000, 1),
        })
        message["execution_events"] = execution_events
        st.session_state.messages.append(message)
        save_chat_history()
        render_message(message)


retry_prompt = begin_retry()
for index, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        render_message(message)
        render_turn_controls(index, message)

prompt = st.chat_input("Ask Miles anything about your car service...", key="miles_input")
next_prompt = retry_prompt if retry_prompt is not None else prompt
if next_prompt and next_prompt.strip():
    process_message(next_prompt.strip())
    st.rerun()

# One toggle controls all diagnostic panels, including the local log path.
if show_debug and booking_preview is not None:
    try:
        state = st.session_state.booking_state
        with booking_preview.container():
            status = state.get("status", "idle")
            st.caption(f"Current state: {status.replace('_', ' ').title()}")
            render_booking_state_flow(state)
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
            with st.expander("Raw booking state", expanded=False):
                st.json(state, expanded=False)
    except Exception:
        logger.exception("Booking preview failed")
        st.sidebar.warning("Booking preview unavailable.")

if log_status is not None:
    if st.session_state.get("chat_log_error", False):
        log_status.warning("Chat history could not be saved to disk.")
    else:
        log_status.caption("Saved locally after each message.")
