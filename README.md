# Miles — Greenfield Motors Service Assistant

Miles is a conversational, RAG-powered service-booking chatbot built for Greenfield Motors, a fictional car dealership.

It answers customer questions using the supplied knowledge base, checks appointment availability, recommends suitable service slots, and books appointments through a backend function only after explicit customer confirmation.

The application combines LLM-based conversation handling with deterministic Python business rules to improve reliability, prevent unauthorized bookings, and reduce hallucinations.

## Features

- Knowledge-base-driven question answering using RAG.
- Semantic search using Gemini embeddings and FAISS.
- Appointment availability checks by service, date, time, and time period.
- Recommendations of up to three eligible appointment slots.
- Multi-turn conversation and context management.
- Structured booking state management.
- Customer name, phone number, vehicle, and service collection.
- Phone number normalization and validation.
- Support for multiple services in one appointment.
- Service duration and operating-hours validation.
- Loaner car eligibility and customer preference handling.
- Keep or Replace workflow for existing session-owned bookings.
- Explicit booking confirmation before persistence.
- Unique booking reference generation.
- File-lock-based booking concurrency protection.
- Conversation correction and booking detail updates.
- Edit and resend functionality.
- Debug mode for inspecting agent execution, tool calls, retrieved knowledge, and booking state.
- Password-protected runtime booking reset for demonstration purposes.

## Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| User Interface | Streamlit |
| Conversation Model | Moonshot (Kimi K2) |
| Embedding Model | Gemini Embeddings |
| Vector Database | FAISS |
| Knowledge Base | Markdown |
| Appointment Persistence | JSON |
| Concurrency Control | FileLock |
| Automated Testing | pytest |
| Deployment | Streamlit Community Cloud |

## Setup Instructions

### 1. Prerequisites

- Python 3.9 or newer.
- Python 3.11 or 3.12 is recommended for a fresh environment.
- A Moonshot API key with access to a tool-capable model.
- A Gemini API key with embedding access.
- An active internet connection for LLM and embedding API requests.

### 2. Clone the Repository

Clone this repository and navigate to the project root.

```bash
git clone <repository-url>
cd greenfield-chatbot
```

### 3. Create a Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

For Windows Command Prompt:

```bash
python -m venv .venv
.venv\Scripts\activate
```

### 4. Install Dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 5. Configure Environment Variables

Copy the provided environment template.

```bash
cp .env.example .env
```

For Windows Command Prompt:

```bash
copy .env.example .env
```

Configure the required API credentials and model settings in `.env`.

```dotenv
MOONSHOT_API_KEY=your_moonshot_api_key
MOONSHOT_MODEL=your_supported_kimi_model
LLM_STREAM_URL=https://api.moonshot.ai/v1/chat/completions

GEMINI_API_KEY=your_gemini_api_key
EMBEDDING_MODEL=your_supported_embedding_model

TIMEZONE=Asia/Kolkata
```

Refer to `.env.example` for the supported configuration variables and default model settings.

The selected Moonshot model must support function calling. The configured Gemini embedding model must match the model used to build the FAISS index.

API keys are not included in the repository. Never commit `.env`, deployment secrets, or real customer information.

### 6. Initialize Runtime Data

```bash
python initialize_data.py
```

This initializes the mutable runtime data using the supplied starter files while preserving the original starter data.

Existing runtime bookings should not be overwritten during normal initialization.

### 7. Build the Vector Index

```bash
python -m rag.vector_store
```

This generates embeddings from the supplied knowledge base and creates the FAISS vector index.

Rebuild the index whenever the knowledge base or embedding model changes.

### 8. Run the Application

```bash
python -m streamlit run app.py
```

Open the URL displayed in the terminal:

```text
http://localhost:8501
```

The application is now ready for interaction.

## How It Works

### System Architecture

```mermaid
flowchart TD
    U[Customer] <--> UI[Streamlit Chat Interface]
    UI <--> A[Conversation Orchestrator]

    A <--> L[Moonshot LLM]
    A <--> S[Structured Booking State]
    A <--> T[Tool Handlers]

    T --> R[Knowledge Base Retriever]
    R --> F[FAISS Vector Index]
    F --> K[Knowledge Base]

    T --> V[Availability Service]
    V --> E[Business Rules]
    V --> D[Runtime JSON Data]

    S --> C[Python Confirmation Gate]

    C --> Q{Explicit Confirmation?}
    Q -->|No| A
    Q -->|Yes| B[Booking Service]

    B --> E
    B --> FL[FileLock]
    FL --> D

    B --> BR[Booking Reference]
    BR --> UI
```

The application separates language understanding, retrieval, conversation state, business validation, and booking persistence.

The LLM interprets customer requests and determines which tools are appropriate. Python services enforce business rules and control all booking-related writes.

### Retrieval-Augmented Generation (RAG)

The knowledge base is the source of dealership-specific facts and policies.

#### Offline Indexing

The indexing pipeline in `rag/vector_store.py`:

1. Reads the supplied `knowledge_base.md`.
2. Splits the document into heading-based sections.
3. Generates embeddings using the configured Gemini embedding model.
4. Normalizes the embedding vectors.
5. Stores them in a FAISS inner-product index.
6. Saves the corresponding chunk metadata.

Heading-based chunking was selected to preserve complete policy descriptions, service information, and pricing tables.

#### Runtime Retrieval

When a customer asks a dealership-related question:

1. The orchestrator identifies the information requirement.
2. The knowledge-base search tool is called.
3. The customer query is converted into an embedding.
4. FAISS retrieves the three most relevant knowledge-base chunks.
5. Retrieved information is returned to the LLM.
6. The LLM generates an answer grounded in the retrieved information.

The model is instructed not to invent dealership-specific facts.

If the available knowledge does not support an answer, Miles should acknowledge that the information is unavailable and suggest contacting Greenfield Motors at 080-1234-5678.

### Conversation Management

The application maintains two separate forms of context:

**Conversation History**

Stores previous customer and assistant messages to support contextual follow-up questions, corrections, and natural conversation.

**Structured Booking State**

Stores the current appointment draft, including:

- Customer name.
- Phone number.
- Vehicle make and model.
- Requested services.
- Selected appointment slot.
- Loaner car preference.
- Existing booking replacement information.
- Confirmation state.

Keeping structured booking state separate from conversational history reduces reliance on the LLM remembering critical booking details accurately.

The structured booking state acts as the source of truth for an ongoing appointment request.

### Tool Selection and Function Calling

The conversation orchestrator provides the LLM with:

- System instructions.
- Conversation history.
- Current local date and time.
- Structured booking state.
- Available tool definitions.

The model interprets the request and may respond directly or request an appropriate function call.

Python executes the approved function and returns its result to the conversation orchestrator.

The tool-calling loop is bounded to prevent uncontrolled execution.

| Function | Responsibility |
|---|---|
| `search_knowledge_base` | Retrieves relevant dealership facts and policies |
| `check_availability` | Checks eligible appointment slots |
| `recommend_next_available_slots` | Recommends up to three suitable alternatives |
| `update_booking_details` | Updates the structured booking draft |
| `book_appointment` | Commits a confirmed appointment through the backend booking service |

The LLM can request information retrieval, availability checks, and booking draft updates.

However, the LLM does not have independent authority to persist an appointment.

The final booking function is invoked by the Python confirmation layer after explicit customer confirmation and backend validation.

## Booking Workflow

```mermaid
flowchart TD
    A[Customer Requests Appointment] --> B[Identify Requested Services]
    B --> C[Check Availability]
    C --> D{Suitable Slot Available?}

    D -->|No| E[Recommend Available Alternatives]
    E --> F[Customer Selects Slot]
    D -->|Yes| F

    F --> G[Collect Customer and Vehicle Details]
    G --> H[Validate Booking Details]

    H --> I{Loaner Car Applicable?}
    I -->|Yes| J[Collect Loaner Preference]
    I -->|No| K[Check Existing Session Booking]
    J --> K

    K --> L{Existing Booking?}
    L -->|Yes| M[Offer Keep or Replace]
    L -->|No| N[Display Booking Summary]
    M --> N

    N --> O{Explicit Yes?}

    O -->|No or Changes| P[Continue or Update Booking Draft]
    P --> H

    O -->|Yes| Q[Acquire File Lock]
    Q --> R[Revalidate Slot and Business Rules]

    R --> S{Booking Still Valid?}
    S -->|No| T[Return Error or Offer Alternatives]
    T --> C

    S -->|Yes| U[Persist Booking and Update Slot]
    U --> V[Return Booking Reference]
```

The chatbot collects all required appointment information, asking for missing details naturally.

Before booking, Miles presents a consolidated summary containing the customer details, vehicle, requested services, appointment date and time, and applicable booking preferences.

The appointment is created only after the customer explicitly confirms the pending booking summary.

If the customer changes any booking details, the existing confirmation is invalidated and an updated summary must be confirmed.

### Python Confirmation Gate

A key design decision is to separate conversational intent from authorization to create a booking.

The LLM may understand that a customer wants an appointment, but that intent alone is insufficient to commit the appointment.

The Python confirmation layer controls the transition from a booking draft to a confirmed appointment.

This prevents scenarios such as:

- Booking before all required details are collected.
- Booking without customer consent.
- Booking after an unconfirmed modification.
- Booking solely because the LLM generates an affirmative response.

The booking service performs its own validation before persisting the appointment.

### Existing Booking: Keep or Replace

When an upcoming appointment associated with the same phone number is owned by the current conversation session, Miles can offer the customer a choice:

- **Keep:** Preserve the existing appointment.
- **Replace:** Create a replacement appointment and cancel the previous one after successful validation.

If multiple session-owned appointments exist, the customer can identify the relevant booking reference.

The original appointment is not cancelled merely because the customer expresses an intention to replace it.

The replacement must proceed through the confirmation workflow.

### Loaner Car Handling

Loaner car handling is integrated into the booking workflow.

The chatbot:

- Explains the dealership's loaner car policy.
- Evaluates eligibility according to the configured business rules.
- Collects the customer's preference when applicable.
- Handles customers who request or decline a loaner car.
- Preserves the preference while collecting other booking details.
- Re-evaluates eligibility when relevant booking details change.

Loaner eligibility is controlled by backend business rules rather than relying entirely on the LLM's interpretation.

Real-time loaner vehicle inventory is not integrated.

## Business Rules and Validation

Business rules are implemented separately from the conversational agent.

The backend validates:

- Supported dealership services.
- Service pricing.
- Service duration.
- Combined duration for multiple services.
- Dealership operating hours.
- Appointment slot availability.
- Customer phone number.
- Loaner car eligibility.
- Existing appointment replacement.
- Required booking information.
- Explicit booking confirmation.

This separation makes critical behaviour more predictable, testable, and easier to maintain.

The LLM is responsible for conversational flexibility, while Python is responsible for enforcing operational constraints.

## Appointment Persistence and Concurrency

The application uses JSON-based persistence, consistent with the supplied assignment requirements.

The original starter data is preserved separately from mutable runtime data.

Runtime files maintain:

- Appointment slot availability.
- Confirmed appointments.
- Booking references.
- Booking status and relevant appointment details.

### Preventing Double Booking

Availability displayed during a conversation is not treated as a permanent reservation.

Another customer may book a slot while the first customer is still providing their details.

To address this, the booking service uses a file lock around the critical booking operation.

The selected slot is revalidated before the appointment is committed.

For example:

1. Customer A and Customer B request the same available slot.
2. Both customers proceed through their respective booking conversations.
3. Customer A confirms first and acquires the booking lock.
4. Customer A's appointment is validated and persisted.
5. Customer B subsequently acquires the lock.
6. Customer B's selected slot is rechecked.
7. If the slot is already taken, the second booking is rejected.

This protects against competing booking requests that share the same runtime files and locking mechanism.

Individual JSON file updates use atomic replacement. However, updating two separate JSON files does not provide the same transactional guarantees as a relational database.

Distributed deployments would require a shared transactional persistence layer.

## Streamlit User Interface

The application provides a conversational chat interface with:

- Multi-turn chat history.
- Booking-related conversations.
- Message editing and resend functionality.
- Error recovery through message retry.
- Optional debugging information.
- Runtime booking reset for testing and demonstrations.

The interface is intentionally lightweight, prioritizing usability and reliable functionality over visual complexity.

### Debug Mode

Debug mode provides visibility into the internal execution of the chatbot.

It can display:

- Agent execution flow.
- Tool calls.
- Tool results.
- Retrieved RAG chunks.
- Structured booking state.

This helps developers understand why the chatbot selected a particular tool, which knowledge was retrieved, and how the booking state changed during a conversation.

Debug mode is intended for development and demonstration, not unrestricted production use.

### Runtime Booking Reset

A password-protected reset option is available for demonstration and testing purposes.

This allows the runtime booking data to be reset without modifying the original starter files.

The reset functionality is destructive to the affected runtime booking data and should only be used in an isolated demonstration environment.

It is not intended to replace a production appointment-management system.

## Project Structure

```text
greenfield-chatbot/
│
├── app.py
├── config.py
├── initialize_data.py
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
│
├── agent/
│   ├── orchestrator.py
│   ├── prompts.py
│   ├── booking_state.py
│   └── confirmation.py
│
├── rag/
│   ├── vector_store.py
│   └── retriever.py
│
├── tools/
│   └── handlers.py
│
├── services/
│   ├── business_rules.py
│   ├── availability_service.py
│   └── booking_service.py
│
├── starter_data/
│   ├── knowledge_base.md
│   └── slots.json
│
├── data/
│
├── vector_index/
│
└── tests/
    ├── conversations.md
    └── Automated test modules
```

### Module Responsibilities

| Module | Responsibility |
|---|---|
| `app.py` | Streamlit interface and session interaction |
| `config.py` | Environment configuration and application paths |
| `initialize_data.py` | Runtime data initialization |
| `agent/orchestrator.py` | LLM interaction and tool execution loop |
| `agent/prompts.py` | System prompts and conversational instructions |
| `agent/booking_state.py` | Structured booking draft management |
| `agent/confirmation.py` | Explicit confirmation and booking execution |
| `rag/vector_store.py` | Knowledge-base indexing |
| `rag/retriever.py` | Semantic knowledge retrieval |
| `tools/handlers.py` | Approved tool interfaces |
| `services/business_rules.py` | Deterministic business validation |
| `services/availability_service.py` | Slot filtering and recommendations |
| `services/booking_service.py` | Appointment persistence and replacement |
| `tests/` | Automated tests and manual conversation scenarios |

The `data/` and `vector_index/` directories contain generated runtime artifacts and are excluded from version control.

## Key Design Decisions and Assumptions

### 1. RAG Instead of Fine-Tuning

RAG was selected because dealership-specific knowledge is relatively small and may change over time.

Updating a markdown knowledge base and rebuilding its index is simpler than fine-tuning a model whenever dealership policies change.

It also provides visibility into the information retrieved for an answer.

### 2. Heading-Based Chunking

The knowledge base is divided into meaningful sections rather than arbitrary fixed-length chunks.

This preserves relationships between service names, prices, operating hours, and policy descriptions.

For the supplied knowledge base, this approach is simple and appropriate.

### 3. FAISS for Semantic Retrieval

FAISS provides lightweight local vector search without requiring an external vector database.

It is sufficient for the small supplied knowledge base and avoids unnecessary infrastructure dependencies.

Normalized embeddings and inner-product search are used for semantic similarity.

### 4. LLM and Deterministic Python Separation

The LLM handles natural language interpretation, conversational responses, and tool selection.

Deterministic Python functions handle business rules, validation, appointment availability, and persistence.

This reduces the risk of inconsistent operational decisions caused by probabilistic model output.

### 5. Structured Booking State

Critical appointment information is maintained independently of the raw conversation history.

This makes booking corrections, confirmation invalidation, and business validation more reliable.

### 6. Explicit Confirmation Outside the LLM

The final booking operation is controlled by Python rather than allowing the model to independently authorize a write operation.

This provides an additional safeguard against accidental or premature bookings.

### 7. JSON Persistence

JSON was selected because it matches the supplied assignment data format and keeps the application easy to run locally.

File locking provides protection for competing booking requests within a shared runtime environment.

A transactional database would be more appropriate for a production deployment.

### 8. Slot and Scheduling Assumptions

The supplied appointment slots cover 11–16 January 2027.

The application does not generate or invent additional appointment slots outside the supplied data.

Dates are interpreted using the Asia/Kolkata timezone.

Time periods are interpreted as follows:

| Period | Time |
|---|---|
| Morning | Before 12:00 PM |
| Afternoon | 12:00 PM–4:59 PM |
| Evening | From 5:00 PM |

Each supplied slot is treated as an independently bookable appointment because service bay capacity is not specified.

For appointments containing multiple services, their durations and base prices are combined.

The combined service duration must satisfy the applicable operating-hours constraints.

### 9. Availability Recommendations

The chatbot recommends up to three eligible appointment slots.

Recommendations consider the requested service, preferred date, time period, and available slots.

The chatbot may offer suitable alternatives when the customer's preferred appointment is unavailable.

It does not invent additional slots merely to satisfy a requested number of recommendations.

### 10. Session-Based Booking Ownership

Existing booking management is limited to appointments associated with the current conversation session.

This avoids introducing an unauthenticated lookup mechanism that exposes appointments belonging to other customers.

Cross-session customer authentication is outside the scope of this assignment.

### 11. Cancellation and Replacement

The replacement workflow applies the configured cancellation policy.

Cancellation is free at least four hours before the appointment; otherwise, a cancellation fee of ₹300 applies.

Fees are represented as booking information and are not collected through an online payment system.

### 12. Lightweight Application Architecture

A single Python application was selected instead of a microservices architecture.

This reduces deployment complexity and makes the implementation easier to understand, test, and modify during the live evaluation.

## Testing

The application has been evaluated using both automated tests and manual end-to-end conversations.

### Automated Tests

Run the complete automated test suite from the repository root:

```bash
python -m pytest tests/ -v
```

For a concise result:

```bash
python -m pytest tests/ -q
```

### Automated Test Results

| Metric | Result |
|---|---|
| Tests Collected | 51 |
| Tests Passed | 51 |
| Tests Failed | 0 |
| Pass Rate | 100% |

The automated tests cover areas including:

- Booking workflows.
- Booking replacement.
- Business-rule validation.
- Phone number normalization and validation.
- Loaner car eligibility.
- Booking state transitions.
- Appointment-related edge cases.

These results represent the latest locally executed automated test suite.

### Manual Conversation Testing

The manual test scenarios are documented in:

```text
tests/conversations.md
```

A total of 20 conversation scenarios were executed through the Streamlit interface.

The scenarios include:

- Knowledge-base question answering.
- Contextual follow-up questions.
- Unsupported knowledge-base questions.
- Vague customer requests.
- Invalid appointment dates.
- Unavailable appointment slots.
- Multiple service requests.
- Booking detail corrections.
- Explicit confirmation handling.
- Existing appointment replacement.
- Duplicate booking prevention.
- Phone number validation.
- Loaner car handling.
- Off-topic requests.
- Prompt injection attempts.

Each conversation documents the customer messages, expected behaviour, and observed test result.

The core functional expectations were satisfied during manual testing, with one recommendation-count observation.

In Test 7, the chatbot returned two appointment recommendations instead of the requested three. This observation should be interpreted in the context of eligible slot availability and is recorded as a recommendation-count discrepancy rather than claiming an unqualified pass for every expectation.

The assignment does not require a fixed number of slot recommendations.

Manual tests use synthetic customer information and isolated runtime booking data.

### Test Coverage Summary

| Testing Method | Result |
|---|---|
| Automated Tests | 51/51 passed |
| Manual Conversations Executed | 20 |
| Minimum Manual Conversations Required | 10 |
| Known Manual Test Observation | Recommendation count in Test 7 |

Automated testing validates selected deterministic behaviours. Manual testing evaluates conversational behaviour and integration with the configured LLM.

Passing these tests does not guarantee identical behaviour across every possible customer conversation.

## Deployment

The application supports local execution and deployment using Streamlit Community Cloud.

For Streamlit deployment:

1. Connect the GitHub repository to Streamlit Community Cloud.
2. Select `app.py` as the application entry point.
3. Configure the required API credentials and model settings using deployment secrets.
4. Deploy the application.

The application includes runtime initialization and vector-index preparation for environments where generated artifacts are not already present.

The knowledge base and starter appointment data are included in the repository. Generated runtime files and vector indexes do not need to be committed.

The hosted application depends on valid provider credentials, API quotas, network connectivity, and the hosting environment.

Runtime JSON data should not be considered durable production storage across deployment restarts or infrastructure changes.

## Security and Privacy

- API keys are loaded through environment variables or deployment secrets.
- `.env` is excluded from version control.
- `.env.example` contains configuration examples rather than real credentials.
- Customer booking information is stored in generated runtime files.
- Synthetic customer information is used for testing and demonstrations.
- Booking creation requires explicit customer confirmation.
- Business rules are enforced through backend validation.
- Existing appointment ownership is restricted to the current conversation session.
- Debug traces are intended for development use.
- The demonstration booking reset is password-protected.

The application is a prototype for the assignment and does not implement production-grade authentication, authorization, or comprehensive privacy controls.

## Known Limitations

### 1. LLM and Embedding Provider Dependency

The application requires access to Moonshot for conversation generation and Gemini for embeddings.

Provider outages, network failures, invalid credentials, or exhausted API quotas can affect chatbot availability.

### 2. Probabilistic LLM Behaviour

Although grounding, structured state, tool restrictions, and deterministic validation reduce hallucinations, an LLM cannot be guaranteed to produce a correct conversational response in every possible situation.

Unusual phrasing and ambiguous requests may require additional clarification.

### 3. Retrieval Limitations

Semantic retrieval may occasionally miss the most relevant knowledge-base section.

The current retrieval approach uses a small number of relevant chunks without advanced reranking or a comprehensive retrieval evaluation dataset.

### 4. JSON Persistence

JSON persistence is suitable for a lightweight demonstration but is not equivalent to a transactional database.

Separate updates to booking records and slot availability do not constitute a single database transaction.

Unexpected interruptions during persistence may require reconciliation.

### 5. Distributed Concurrency

File locking provides protection when booking requests share the same runtime files and locking mechanism.

It does not provide distributed concurrency protection across independent deployments or isolated storage environments.

Comprehensive concurrent-load and fault-injection testing remains future work.

### 6. Session-Local Conversation State

Conversation history and structured booking state are maintained within the current session.

Starting a new session may lose the current booking draft.

Authenticated cross-session customer lookup is not implemented.

### 7. Limited Appointment Inventory

The application operates on the supplied appointment slots for January 2027.

It does not generate new appointment inventory automatically.

Once the supplied dates expire or all eligible slots are booked, availability becomes limited.

### 8. Cancellation and Rescheduling Scope

Replacement of eligible session-owned bookings is supported.

Standalone cancellation and rescheduling of historical appointments across different customer sessions are outside the current scope.

### 9. Loaner Vehicle Inventory

The chatbot handles loaner car eligibility and customer preference according to the business rules.

It does not integrate with a real-time loaner vehicle inventory or fleet management system.

### 10. Recommendation Count

The chatbot recommends up to three suitable appointment slots.

During one manual conversation, only two recommendations were returned instead of the requested three.

Recommendation completeness may depend on eligible inventory and conversational tool execution.

### 11. Deployment Persistence

Streamlit Community Cloud is used as a demonstration environment.

Local runtime JSON files may not persist reliably across application restarts or redeployments.

### 12. Production Security

Production-grade customer authentication, role-based administration, rate limiting, sensitive-data redaction, payment processing, and comprehensive audit logging are outside the current implementation scope.

## What I Would Do With One More Week

### 1. Transactional Database

Replace JSON persistence with PostgreSQL.

Introduce:

- Database transactions.
- Unique constraints for appointment slots.
- Row-level locking.
- Idempotent booking requests.
- Reliable booking replacement transactions.

This would improve booking consistency and support distributed deployments.

### 2. Improve RAG Evaluation

Build a labelled evaluation dataset for dealership-specific questions.

Measure:

- Retrieval relevance.
- Answer correctness.
- Groundedness.
- Unknown-question handling.
- Hallucination rate.

Evaluate whether hybrid search, query rewriting, or reranking provides measurable improvements.

### 3. Expand Automated Conversation Testing

Introduce automated multi-turn regression tests covering complete customer conversations.

Include concurrent booking tests, persistence failure tests, repeated confirmation attempts, and model response variations.

### 4. Improve Customer Appointment Management

Introduce authenticated customer lookup, standalone cancellation, and appointment rescheduling across sessions.

This would make the chatbot more useful beyond the initial booking workflow.

### 5. Improve Deployment Reliability

Introduce stronger API retry policies, provider timeout handling, persistent storage, rate limiting, health checks, and structured monitoring.

### 6. Improve Security and Observability

Introduce:

- Sensitive customer information redaction.
- Structured application logs.
- Audit trails for booking changes.
- Role-based administrative controls.
- Better operational metrics.

### 7. Extend Dealership Integration

Integrate real-time service bay capacity, technician availability, loaner vehicle inventory, and dealership management systems.

These additions would move the application closer to a production-ready service assistant.

## Example Conversation

The following illustrates the intended booking workflow. Actual slot availability and assistant wording may vary.

**Customer:** I want to book an oil change.

**Miles:** Certainly. Do you have a preferred appointment date?

**Customer:** Monday morning.

**Miles:** Here are the available appointment slots for Monday morning.

**Customer:** I would like the 9 AM slot.

**Miles:** May I have your name?

**Customer:** Rahul Sharma.

**Miles:** Could you provide your phone number?

**Customer:** 9876543210.

**Miles:** What is the make and model of your car?

**Customer:** Hyundai i20.

**Miles:** Here is your appointment summary. Please review the details and confirm whether you would like to proceed with the booking.

**Customer:** Yes.

**Miles:** Your appointment has been successfully booked. Here is your booking reference.

## Conclusion

Miles demonstrates how a conversational LLM can be combined with retrieval-augmented generation, structured conversation state, and deterministic backend services to support a reliable appointment-booking workflow.

The implementation prioritizes grounded responses, explicit customer confirmation, business-rule enforcement, predictable booking behaviour, and transparent handling of limitations.

The architecture is intentionally lightweight while maintaining clear separation between conversation handling, knowledge retrieval, availability checks, and appointment persistence.

