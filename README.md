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
