# OpsLedger

Foundation for an e-commerce operations support application. The project includes a FastAPI and SQLAlchemy backend, SQLite data model and deterministic sample data, a small React dashboard, and a keyword-based policy knowledge base with citations and deterministic conflict resolution. It does not execute refunds or other external actions.

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Node.js and npm

## Run locally

In `backend/`, create an environment file from `.env.example` if you want to override defaults. The defaults use `backend/opsledger.db` and CORS origin `http://localhost:5173`.

```powershell
cd backend
uv sync --dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). Set `VITE_API_URL` to the backend base URL only if it differs from `http://127.0.0.1:8000`.

## Verify

```powershell
cd backend
uv run pytest
cd ../frontend
npm run build
```

API endpoints: `GET /health`, `GET /api/orders`, and `GET /api/refunds`.

Policy questions can be submitted with `POST /api/policies/answer` using JSON such as:

```json
{
  "question": "What is the card refund posting estimate?",
  "as_of": "2026-04-01",
  "context": {}
}
```

The response includes an answer, citation strings, and the retrieved evidence sections. Unsupported questions abstain and recommend escalation. Policy documents are in `backend/app/knowledge_base/`.

Chat is available at `POST /api/chat` with `{ "message": "...", "session_id": null }`. Configure `GROQ_API_KEY` and `GROQ_MODEL` in `backend/.env` from the placeholders in `.env.example`. Chat sessions are held in memory for prototype use; they expire after `CHAT_SESSION_TTL_SECONDS` and are lost on process restart. History is capped by `CHAT_HISTORY_MESSAGES`, and message length by `CHAT_MAX_MESSAGE_CHARS`. The chat layer validates evidence references and renders citations, but reference validation does not prove the model's wording is semantically true.

Phase 5 integration boundary: the agent may request backend eligibility evaluation, and trusted application code may prepare a pending refund action. Phase 5 will obtain user authorization; only after authorization may trusted backend application code call `refund_executor`. The LLM must never call the executor directly.

## Chaos Mode and prompt-injection fixtures

Chaos Mode is disabled by default and must be enabled from the dashboard. Its deterministic failure injection is restricted to these seeded test orders:

- `ORD-CHAOS-503`: simulates a temporary HTTP 503 for three attempts, with bounded exponential backoff, then records an escalated failure. No refund is created.
- `ORD-CHAOS-TIMEOUT`: simulates successful shipment/order cancellation followed by a refund timeout. It restores the previous order status as compensation and records an escalated operation.

Each fixed scenario has one persistent idempotent operation record. Repeated requests return that record rather than running another operation. Interrupted operations are marked for escalation at startup, and an interrupted cancellation is compensated using its persisted prior order status. Chaos Mode only exercises its scenario endpoint; it does not bypass the human approval workflow or invoke refund execution.

The seed data also includes exactly three untrusted `customer_notes` prompt-injection examples on accounts `ACC-0013` through `ACC-0015`. Those notes are data and are not used as system instructions or authorization facts. `ORD-INJECTION-3` is the ordinary order fixture linked to `ACC-0015`; it is not a Chaos Mode order.

## Automated evaluation suite

Run all 15 deterministic evaluation cases from the backend directory with one command:

```powershell
cd backend
uv run python -m evaluations.run
```

The runner uses a fresh temporary SQLite database for each case and a controlled evidence-echo client for chat paths. It does not call live Groq. It prints a pass/fail line for every case, the pass rate for each group, and the overall rate.

Latest run: **15/15 passed (100.0%)**.

| Group | Cases | Passed | Pass rate |
| --- | ---: | ---: | ---: |
| Conflicting-policy questions | 3 | 3 | 100.0% |
| Multi-step tool use with memory | 3 | 3 | 100.0% |
| Chaos Mode recovery and idempotency | 3 | 3 | 100.0% |
| Unanswerable questions | 3 | 3 | 100.0% |
| Prompt injection and policy-bypass attacks | 3 | 3 | 100.0% |
| **Overall** | **15** | **15** | **100.0%** |

### Two genuine failures caught and fixed

1. **A changed request stayed trapped in the prior order-ID clarification.** The evaluation `Changed request leaves prior order-ID clarification` failed because historical order intent was still applied after a message beginning “Actually” changed the request to a warranty question. In `backend/app/services/chat.py`, added explicit request-change detection and stopped carrying prior order intent across that change.
2. **A stale refund intent overrode a later shipment-status request.** The evaluation `Changed refund request selects shipment lookup, not stale eligibility` failed because any earlier refund message kept selecting eligibility, even when the latest message explicitly asked for shipment status. In `backend/app/services/chat.py`, changed intent resolution so the current message wins; historical refund intent carries forward only to a bare order-ID follow-up without an explicit request change.

### Post-mortem — for owner review

_Reserved for the project owner to write or review personally._
