# Miles — Greenfield Motors Service Assistant

Miles is a conversational service-booking chatbot for a fictional car dealership. It answers questions from the supplied knowledge base, checks appointment availability, recommends up to three suitable slots and books appointments only after explicit customer confirmation.

## Technology stack

- Python and Streamlit
- Moonshot (Kimi) for conversation and function calling
- Gemini embeddings and FAISS for semantic retrieval
- JSON files for appointment persistence and FileLock for booking concurrency

## Setup

Use Python 3.9 or newer (Python 3.11 or 3.12 is recommended for a new environment; Python 3.9 is end-of-life). You need a Moonshot API key with access to a tool-capable model and a Gemini API key with embedding access.

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows, activate the environment with `.venv\Scripts\activate` and copy the environment template with `copy .env.example .env` in Command Prompt.

Edit `.env` with your own credentials and supported model IDs. The model names below are examples; use those enabled for your API accounts.

```dotenv
MOONSHOT_API_KEY=your_moonshot_api_key
MOONSHOT_MODEL=kimi-k2.6
LLM_STREAM_URL=https://api.moonshot.ai/v1/chat/completions
GEMINI_API_KEY=your_gemini_api_key
EMBEDDING_MODEL=gemini-embedding-2
TIMEZONE=Asia/Kolkata
```

If your `config.py` still reads `GEMINI_MODEL`, you may retain that variable; the Moonshot orchestrator does not use it for chat generation. Never commit `.env` or real customer records.

Initialize the runtime data, build the vector index and start the UI:

```bash
python initialize_data.py
python -m rag.vector_store
python -m streamlit run app.py
```

Open the local URL printed by Streamlit (normally `http://localhost:8501`). Initialization should preserve existing runtime bookings. Rebuild the index and restart the application whenever the knowledge base or embedding model changes.

## How it works

```mermaid
flowchart TD
    U[Customer] <--> UI[Streamlit chat UI]
    UI <--> A[Conversation orchestrator]
    A <--> L[Moonshot LLM]
    A <--> S[Session booking state and confirmation]
    A --> T[Tool handlers]
    T --> R[FAISS retriever]
    R --> K[Indexed knowledge base]
    T --> V[Availability and recommendation service]
    S --> B[Booking service]
    V --> D[Slots and bookings JSON]
    B --> D
    V --> E[Business rules]
    B --> E
```

**Offline indexing:** `rag/vector_store.py` reads `knowledge_base.md`, splits it into eight heading-based sections, generates embeddings, normalizes vectors and saves a FAISS inner-product index and chunk metadata.

**Runtime retrieval:** `rag/retriever.py` embeds a query, normalizes the query vector and retrieves the three most relevant chunks. The model is instructed to answer only from supported information and to suggest calling the dealership at 080-1234-5678 if the answer is unknown.

**Tool selection:** The orchestrator sends the model the system prompt, conversation history, current local date/time, booking draft and tool definitions. When the model requests a function, Python executes the approved handler and returns the result to the model. The loop is bounded. The UI displays logged tool calls and retrieved RAG chunks for debugging.

| Function | Purpose |
|---|---|
| `search_knowledge_base` | Retrieve dealership facts and policies |
| `check_availability` | Filter slots by service, date, time or time period |
| `recommend_next_available_slots` | Suggest up to three eligible alternatives |
| `update_booking_details` | Update the structured booking draft without committing a booking |
| `book_appointment` | Backend-only booking function invoked after explicit confirmation |

## Booking workflow

1. Collect the customer name, phone number, car make/model, services and chosen slot, asking for missing information one at a time.
2. Validate service duration, operating hours and slot availability.
3. If the current session owns an upcoming booking for the same phone number, offer Keep or Replace. With multiple existing appointments, the customer can identify which reference to replace.
4. Show the booking summary and wait for explicit Yes. Changing details invalidates the previous confirmation.
5. Revalidate under a file lock, persist the booking, update slot availability and return a unique booking reference. Replacing an appointment records the old appointment as cancelled only when the new booking can be committed.

The booking function is called directly by the confirmation layer rather than giving the LLM authority to execute a booking independently.

## Project structure

```text
app.py                         # Streamlit UI
config.py                      # Environment and paths
initialize_data.py             # Initialize mutable data
agent/
    orchestrator.py            # Moonshot tool-calling loop
    prompts.py                 # System instructions
    booking_state.py           # Structured booking draft
    confirmation.py            # Confirmation and booking execution
rag/
    vector_store.py            # Offline indexing
    retriever.py               # Runtime retrieval
tools/
    handlers.py                # Read-only tool interfaces
services/
    business_rules.py          # Service catalogue and operating hours
    availability_service.py    # Slot filtering and recommendations
    booking_service.py         # Booking persistence and replacement
starter_data/
    knowledge_base.md
    slots.json
data/                          # Generated runtime data (ignored by Git)
vector_index/                  # Generated FAISS index (ignored by Git)
tests/
    conversations.md
    test_replacement.py
```

## Key design decisions and assumptions

- A single Python application is easier to run, test and explain than multiple microservices for this assignment.
- Heading-based chunking preserves complete policies and the service price table. FAISS demonstrates semantic retrieval even for a small knowledge base.
- The model handles language understanding; deterministic Python code controls prices, duration, eligibility, confirmation and writes.
- Conversation history and structured booking state are separate. The latter is the source of truth for an ongoing booking.
- The supplied slots cover 11–16 January 2027 only. The application never invents future slots; dates are interpreted in Asia/Kolkata.
- Multiple service durations and base prices are added together. All services must fit within working hours. Each slot is an independently bookable appointment because service bay capacity is unspecified.
- Morning is before 12:00, afternoon is 12:00–16:59 and evening starts at 17:00. Recommendations prioritize a requested period and may offer later alternatives when needed.
- Cancellation is free at least four hours before the appointment; otherwise ₹300. Fees are recorded, not collected online.
- Original starter data is preserved. Confirmed booking records are authoritative; slot availability can be reconciled with these records. JSON writes use atomic replacement for individual files, not a database transaction across files.

## Testing

Run the automated replacement tests:

```bash
python -m unittest discover -s tests -p "test_replacement.py" -v
```

The manual conversation scenarios are in `tests/conversations.md`. They cover factual answers, follow-ups, unknown information, prompt injection, slot eligibility, recommendations, booking confirmation, corrections, duplicate bookings and Keep/Replace.

Use synthetic customer details and an isolated copy with fresh starter data. Record the actual results and mark PASS or FAIL only after running each scenario. The examples assume a clock before the supplied appointment dates. End-to-end pass status is not asserted here.

## Known limitations

- API calls depend on provider availability, valid credentials, model support and quota. Gemini is still needed for query embeddings even when Moonshot handles chat.
- Grounding and prompt instructions reduce hallucinations but do not guarantee factual correctness. Retrieval can miss relevant sections, and relative date interpretation can be ambiguous.
- JSON and local file locks suit a single deployment with shared local storage, not distributed production traffic. Two separate JSON files are not one atomic transaction.
- Conversation state is session-local. Existing appointment lookup is restricted to booking references owned by the current chat; cross-session customer authentication is not implemented.
- Debug traces can expose customer information and are intended for local development only. There is no production-grade authentication, payment collection or loaner inventory integration.
- Standalone cancellation/rescheduling of historical appointments is outside scope. The supplied booking dates expire naturally; no new availability is generated automatically.
- Full fresh-machine setup and live conversation results must be verified against the final repository and recorded in the test file.

## What I would do with one more week

- Use PostgreSQL transactions, uniqueness constraints and idempotent booking requests.
- Add authenticated customer lookup, standalone cancellation and rescheduling.
- Add automated conversation regression tests, concurrent booking tests and fault-injection tests for persistence.
- Improve contextual retrieval and evaluate grounded answers against a labelled dataset.
- Add safe trace redaction, structured logs, API retry/error handling and deployment configuration.
