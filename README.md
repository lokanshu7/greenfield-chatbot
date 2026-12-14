# Miles — Greenfield Motors Service Assistant

Miles is a RAG-powered conversational service assistant for Greenfield Motors. It answers dealership-related questions, checks appointment availability, and books service appointments through a validated, confirmation-driven workflow.

The main design principle is simple: **the LLM handles conversation; Python controls booking decisions and writes.**

- **Repository:** [greenfield-chatbot](https://github.com/lokanshu7/greenfield-chatbot)
- **Live Demo:** [Miles — Streamlit App](https://greenfield.streamlit.app/)
- **Tests:** [Conversation test suite](tests/conversations.md)

## 1. Features and technology

- Knowledge-grounded answers, contextual follow-ups and a fallback for unsupported questions.
- Availability checks and up to three eligible appointment recommendations.
- Multi-service bookings, phone validation, service-duration checks and loaner preferences.
- Explicit confirmation, booking references, duplicate-booking prevention and session-owned appointment replacement.
- Streamlit chat with edit/resend, optional debug views and a password-protected demo reset.

| Component | Technology |
|---|---|
| UI | Streamlit |
| Conversation and tool selection | Moonshot / Kimi K2 |
| Embeddings | Gemini |
| Vector search | FAISS |
| Business logic | Python |
| Persistence and concurrency | JSON + FileLock |
| Testing | pytest and manual conversations |
| Hosting | Streamlit Community Cloud |

## 2. Setup on a fresh machine

### Prerequisites

Python 3.11 or 3.12 is recommended. The reported local test run used Python 3.9.6, which is now end-of-life. Live execution requires internet access, a Moonshot API key for a tool-capable model and a Gemini API key for embeddings.

```bash
git clone https://github.com/lokanshu7/greenfield-chatbot.git
cd greenfield-chatbot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows Command Prompt, use `.venv\Scripts\activate` and `copy .env.example .env` instead.

### Configure credentials

Fill in `.env` using your own credentials. The repository includes a template, not real keys.

| Variable | Purpose |
|---|---|
| `MOONSHOT_API_KEY` | Conversation API credential |
| `MOONSHOT_MODEL` | Tool-capable Kimi model available to your account |
| `LLM_STREAM_URL` | `https://api.moonshot.ai/v1/chat/completions` |
| `GEMINI_API_KEY` | Embedding API credential |
| `EMBEDDING_MODEL` | Supported Gemini embedding model |
| `TIMEZONE` | `Asia/Kolkata` |
| `DEMO_ADMIN_PASSWORD` | Optional password to enable demo booking reset |

Use model identifiers supported by your API accounts. The embedding model must be the same during indexing and retrieval. Never commit `.env` or real credentials.

### Initialize and run

```bash
python initialize_data.py
python -m rag.vector_store
python -m streamlit run app.py
```

Open `http://localhost:8501`. The initialization command creates missing runtime files without overwriting existing bookings. Streamlit also initializes missing runtime data and builds a missing vector index on startup. Rebuild the index if the knowledge base or embedding model changes.

The supplied appointment inventory uses January 2027 dates. For testing after those dates expire, update the test inventory and corresponding expected results in an isolated copy.

## 3. How it works

### Architecture

```mermaid
flowchart TD
    U[Customer] <--> UI[Streamlit chat]
    UI <--> A[Python orchestrator]
    A <--> S[Booking state and history]
    A --> G{Pending confirmation?}
    G -->|Other request| L[Kimi K2: interpret and select tools]
    L -->|Tool call| T[Python tool handlers]
    T --> R[Gemini embeddings + FAISS]
    R --> KB[Knowledge base]
    T --> V[Availability and business rules]
    V --> D[(Runtime JSON)]
    T --> S
    T -->|Tool result| L
    L -->|Response| A
    G -->|Authorized final Yes| B[Booking service]
    B --> F[FileLock + revalidation]
    F --> D
    B -->|Reference or rejection| UI
```

The orchestrator supplies the model with the system prompt, local date/time, recent conversation context, structured booking draft and tool definitions. The model can answer or request a tool; Python validates arguments, executes approved functions and returns their results to the model. The loop is bounded to five tool-execution rounds.

### RAG pipeline

```mermaid
flowchart LR
    K[knowledge_base.md] --> C[Heading-based chunks]
    C --> E[Gemini embeddings]
    E --> I[Normalized FAISS index]
    Q[Customer query] --> QE[Query embedding]
    QE --> I
    I --> R[Top 3 relevant chunks]
    R --> L[Grounded LLM answer]
```

Heading-based chunks preserve service tables and related policy details. FAISS uses normalized vectors and inner-product similarity. The model is instructed to answer dealership questions from retrieved information and, when information is unsupported, acknowledge the gap and suggest contacting the dealership at **080-1234-5678**. Retrieval and prompting reduce hallucinations but do not eliminate them.

### Tool selection

| Function | When it is used |
|---|---|
| `search_knowledge_base` | Pricing, opening hours and policy questions |
| `check_availability` | Checking a requested date, time or time period |
| `recommend_next_available_slots` | Finding eligible alternatives or upcoming appointments |
| `update_booking_details` | Capturing or correcting customer, vehicle, service and slot details |
| `book_appointment` | Committing an authorized appointment; called by Python, not exposed as an unrestricted LLM tool |

Tool results are the source of truth for availability. Service pricing, durations and eligibility are calculated by backend rules, not by the model alone.

## 4. Booking and confirmation flow

```mermaid
flowchart TD
    A[Customer requests service] --> B[Check eligible slots and collect missing details]
    B --> C{Loaner preference needed?}
    C -->|Yes| D[Ask for loaner preference]
    C -->|No| E{Existing session-owned booking?}
    D --> E
    E -->|Yes| F[Ask Keep or Replace]
    E -->|No| G[Display official booking summary]
    F --> G
    G --> H{Explicit final Yes?}
    H -->|Change or uncertainty| I[Invalidate authorization and retain or update draft]
    I --> B
    H -->|Yes| J[Verify confirmation snapshot]
    J --> K[Acquire lock and revalidate slot]
    K -->|Valid| L[Persist booking and return reference]
    K -->|Unavailable or changed| M[Reject or offer alternatives]
    M --> B
```

The exact order of detail collection can vary with the conversation. Loaner preference may be collected early, before the slot or customer details are complete.

- Booking state tracks customer name, phone, vehicle, services, selected slot and preferences separately from chat history.
- Python generates the official summary and records a confirmation snapshot. Changes invalidate authorization; the customer must confirm the updated details.
- A Yes to a loaner request is not a Yes to book an appointment. Ambiguous or conditional confirmation does not authorize a write.
- Replacement cancels the previous session-owned appointment only when the replacement is successfully committed.
- Multiple service durations are added together and checked against operating hours. Loaners require a duration strictly greater than two hours and remain subject to availability and a valid licence.

### Preventing double booking

Availability checks and displayed summaries do not reserve slots. If two users select the same slot, both can initially see it as available. On final confirmation, the booking service acquires a shared file lock, reads the latest data and revalidates the slot. The first successful commit takes the slot; the other request is rejected.

`bookings.json` is authoritative for active bookings, while `slots.json` is an availability projection reconciled against booking records. JSON files are replaced atomically individually. This protects competing requests sharing the same files and lock, but is not a distributed database transaction.

## 5. Key design decisions and assumptions

| Decision | Reason |
|---|---|
| RAG rather than fine-tuning | The small dealership knowledge base can be updated and re-indexed directly. |
| Heading-based chunks and FAISS | Preserve policy context without requiring an external vector database. |
| Native function calling | Keep the orchestration explicit and easy to inspect without a heavy agent framework. |
| Structured booking state | Preserve critical details reliably across corrections and interruptions. |
| Python confirmation gate | Separate conversational intent from authorization to write booking data. |
| JSON and FileLock | Fit the supplied starter data and prevent competing writes in a shared local deployment. |
| Session-owned replacement | Avoid exposing or cancelling another customer's booking based only on a phone number. |

Assumptions: Indian mobile numbers, Asia/Kolkata time, fixed supplied slot inventory and sequential service durations within one appointment. The system treats each slot ID as a single bookable appointment; it does not model technician or service-bay capacity across overlapping slots. Loaner availability is not independently verified.

## 6. Project structure

```greenfield-chatbot/
├── app.py                       # Streamlit UI and session management
├── config.py                    # Environment configuration and file paths
├── initialize_data.py           # Runtime data initialization
├── agent/
│   ├── orchestrator.py          # LLM and tool execution loop
│   ├── prompts.py               # Conversation and grounding instructions
│   ├── booking_state.py         # Structured booking draft and validation
│   ├── confirmation.py          # Booking summary and confirmation gate
│   └── execution_flow.py        # Observable agent execution flowchart
├── rag/                         # Embeddings, FAISS indexing and retrieval
├── tools/                       # Approved function-call handlers
├── services/                    # Business rules, availability and persistence
├── starter_data/                # Original knowledge base and appointment slots
├── tests/                       # Automated tests and manual conversations
├── .devcontainer/               # Development environment configuration
├── .env.example                 # Environment variable template
├── .gitignore                   # Excludes secrets and generated runtime files
├── requirements.txt             # Python dependencies
└── README.md                    # Setup, architecture and project documentation
```

Generated `data/` and `vector_index/` directories are ignored by Git. Runtime data includes booking records, slot flags and local chat logs.

## 7. Testing

```bash
python -m pytest tests/ -v
```

Reported local run: **51 passed, 0 failed, 7 dependency/environment warnings in 0.42 seconds**. The suite uses isolated temporary data and mocks model calls where applicable.

| Automated test area | Passed |
|---|---:|
| Booking flow and regression | 5/5 |
| Business rules | 6/6 |
| Confirmation | 6/6 |
| Loaner workflow | 11/11 |
| Phone validation | 8/8 |
| Replacement | 6/6 |
| Weekday recommendations | 9/9 |

[Manual conversation results](tests/conversations.md): 20 scenarios reported executed through Streamlit, including vague requests, unsupported questions, prompt injection, past dates, taken slots, conditional confirmation and end-to-end booking. Two observations are worth noting:

- **TC-07:** Two rather than three recommendations were displayed; the third slot may have been unavailable, but its eligibility was not independently verified.
- **TC-17:** The closing-time conflict was explained after service selection rather than during initial exploration; the invalid slot was rejected before booking.

The manual results are recorded observations, not an independent certification of every expectation. The stale-slot scenario checks sequential competing confirmations; no simultaneous load test has been performed. Passing deterministic tests does not guarantee all live LLM responses are correct.

## 8. Deployment and debug mode

The application is deployed using Streamlit Community Cloud with provider credentials configured as deployment secrets. To deploy another instance, connect this repository, select `app.py`, and configure the same required environment settings. The hosted demo uses server-side credentials; visitors do not need their own keys.

Debug Mode exposes the execution flow, tool arguments/results, retrieved chunks and booking state. The flowchart shows observable application events, not private model reasoning. The optional password-protected reset is for isolated demo inventory only; it archives and resets runtime booking data. Use synthetic customer information in demonstrations. Debug visibility is not an access-control mechanism.

## 9. Known limitations

- **LLM and retrieval:** Unusual wording, missed chunks or unsupported questions can still cause incorrect responses. Provider outages and exhausted quotas can interrupt execution.
- **Persistence:** JSON and FileLock are suitable for a single shared storage environment, not independent cloud instances. Hosted runtime files may be lost on redeployment or restart.
- **Scheduling:** Fixed slot inventory; no automatic future slots, overlapping service-bay scheduling or live loaner inventory.
- **Customer management:** Session-based ownership only; authenticated cross-session lookup, standalone cancellation and rescheduling are outside scope.
- **Privacy and security:** No production authentication, rate limiting or comprehensive PII redaction. Debug traces and local chat logs may contain supplied customer information.
- **Testing:** Live conversation evaluation is manual; full concurrent-load and fault-injection testing remain unimplemented. Dependency warnings were observed in the Python 3.9 test environment.

## 10. What I would do with one more week

1. **Transactional storage:** Move bookings to PostgreSQL with transactions and a uniqueness constraint on active slot bookings; add concurrent-write and recovery tests.
2. **Conversation evaluation:** Automate multi-turn tests and measure grounding, retrieval relevance and refusal correctness across prompt changes.
3. **Customer appointment management:** Add authenticated lookup, cancellation and rescheduling beyond the current chat session.
4. **Operational reliability:** Add provider retry policies, durable hosting storage, rate limits, PII redaction and restricted debug access.

These improvements prioritize correctness and operational reliability rather than adding more chatbot features.
