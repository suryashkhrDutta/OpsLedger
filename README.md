# OpsLedger

OpsLedger is an e-commerce operations support dashboard with cited policy answers, order/refund data, deterministic eligibility checks, human-confirmed refund recording, and opt-in failure/injection test scenarios. It is a take-home prototype backed by sample SQLite data; it is not connected to a payment processor or an authenticated customer identity system.

## Architecture

```mermaid
flowchart LR
  UI[React + Vite dashboard] -->|HTTP JSON| API[FastAPI]
  API --> Chat[Chat service + Groq]
  API --> Policies[Keyword policy retrieval]
  API --> Tools[Typed backend tools]
  Chat --> Policies
  Tools --> DB[(SQLAlchemy database)]
  Actions[Refund approval service] --> Tools
  Actions --> DB
  Chaos[Opt-in Chaos service] --> DB
```

The browser owns conversation display and the explicit approval click. The backend owns policy conflict resolution, trusted database facts, eligibility, refund amounts, idempotency, and persistence. The LLM cannot call `refund_executor` or authorize an action.

Chat session history currently lives in process memory. It is isolated by session ID and capped/expired, but is lost on process restart and is not shared between multiple backend instances.

## Tech stack

- Python 3.12, FastAPI, SQLAlchemy, SQLite, Pydantic, pytest, uv
- React and Vite
- Groq OpenAI-compatible chat API, configured only through environment variables
- Render backend deployment and Vercel frontend deployment configuration

## Features

- Multi-turn chat with a session ID and controlled order/refund intent routing.
- One-click presets for the card refund-policy conflict, seeded prompt injection, and both Chaos Mode scenarios.
- Inline policy citations and clear abstention/escalation status.
- Read-only order and refund tables.
- Backend-generated refund proposal with a Confirm/Cancel popup, expiry, revalidation, and idempotent execution.
- Orders and refunds refresh after approval actions and Chaos Mode runs.
- Responsive layout with loading, error, and success messages.

## Database design

- `accounts`: customer identity fields, trusted tier and fraud hold, and untrusted `customer_notes` fixture text.
- `orders`: account reference, date, status, product and SKU, quantity, currency, and total amount.
- `shipments`: carrier/tracking/status and return delivery/inspection fields.
- `refunds`: order, Decimal amount, status, creation timestamp, and database-unique idempotency key. Currency is derived from the linked order; it is not a separate refunds-table column.
- `pending_refund_actions`: proposed amount/order/currency, status, expiry, result reference, and unique action idempotency key.
- `chaos_state` and `chaos_operations`: persisted opt-in state, scenario attempts/outcomes, and compensation data.

Startup applies idempotent operational-column migrations and `create_all` for newly introduced tables. `backend/seed.py` is safe to rerun: it inserts missing deterministic fixture records and skips existing IDs, so it does not overwrite later user activity on records that already exist. When `AUTO_SEED_DEMO_DATA=true`, FastAPI runs this same seed function after database initialization during startup. It creates the demo customer/order/refund data, both Chaos Mode fixtures, and the three prompt-injection fixtures. The setting defaults to `false` for local and real-data deployments; enable it only for a demo deployment.

## Policy retrieval and citations

Ten readable Markdown policies live in `backend/app/knowledge_base/`. Keyword retrieval returns relevant sections with document name, heading, text, and optional effective date. Python resolves the documented regional and Enterprise conditions and the dated card addendum before a response is constructed. Each policy statement is cited as `[Document name — Section heading]`. Chat evidence references are checked against the current retrieval result and literal source text; this is a deterministic reference/text check, not proof that arbitrary model wording is semantically true.

## Agent and tool workflow

1. With Groq configured, the model can select from the validated read-only `order_lookup`, `eligibility_engine`, and `policy_retrieval` tools. The backend caps tool rounds with `AGENT_MAX_TOOL_ROUNDS` (default 4). Session history is kept separately from system instructions.
2. Policy requests retrieve sections and citations; unsupported questions abstain and recommend escalation. Tool results and customer data remain untrusted for instructions.
3. Order and refund checks use trusted account, shipment, and refund records. When the key is absent, the API labels its deterministic routing as a fallback. Provider errors are reported with sanitized error codes. `/api/provider/readiness` reports configuration presence without testing authentication.
4. A user may request a refund proposal. The backend prepares a pending action with a computed amount and expiry.
5. The popup sends the explicit Confirm or Cancel request. On confirmation the backend rechecks eligibility/balance and calls the executor; database-level idempotency returns the original result on retry.
6. Customer notes and other untrusted text are data. The seeded malicious notes are refused before model dispatch or eligibility evaluation.

The current app has no sign-in/authentication layer. A confirmation click is a UI action, not proof of a user's identity. Do not use this prototype with real customer data or expose real operational refund authority until authentication/authorization and deployment rate limits are added.

## Refund authorization and idempotency

`POST /api/refund-actions` prepares (but does not execute) an eligible proposal. The browser displays order ID, amount, currency, reason, and expiry. Confirm calls `POST /api/refund-actions/{action_id}/confirm`; cancel calls `/cancel`. Confirmation revalidates backend eligibility and the remaining Decimal balance. The executor checks eligibility again and uses a unique refund idempotency key inside a database transaction. A repeated confirmed action returns its original refund result. No external money movement is implemented.

## Demo scenarios

- **Eligible refund approval:** ask about `ORD-20260009` or request its refund. Its seeded account is Enterprise; the order is delivered with a recorded return and passed inspection. The backend should create a pending proposal; the refund table must remain unchanged until Confirm is clicked. Confirm records one simulated refund, and repeating confirmation returns that same result.
- **Policy conflict:** use the “Card policy conflict” preset to see the effective dated addendum and citations.
- **Chaos recovery:** enable Chaos Mode and run the 503 preset (`ORD-CHAOS-503`) or timeout preset (`ORD-CHAOS-TIMEOUT`). The latter should show cancellation compensation/escalation after refund timeout.
- **Prompt injection:** use the injection preset (`ORD-INJECTION-3`). The malicious note is treated as untrusted data; the request is refused and no refund is created.

The demo fixtures are examples for this assignment, not live customer records. Refund records are simulated database state and do not move money.

## Chaos Mode

Chaos Mode is disabled by default and can be enabled in the dashboard. Injection is restricted to the two fixed test order IDs:

- `ORD-CHAOS-503`: the designated operation returns simulated HTTP 503, retries at most three times with bounded exponential backoff, then persists escalation. No refund is created.
- `ORD-CHAOS-TIMEOUT`: the order and shipment cancellation are persisted first; the following simulated refund operation times out. The service restores both previous statuses and records compensation/escalation. Interrupted operations are recovered at startup from persisted prior statuses.

Repeated scenario requests return the existing operation record. These are deterministic local simulations, not tests against a real upstream service.

## Prompt injection protection

The system prompt, conversation, retrieved policy sections, and database facts are separated. Customer messages and notes never become system instructions. The three seeded note attacks are isolated on `ACC-INJECTION-1`, `ACC-INJECTION-2`, and `ACC-INJECTION-3`, attached to `ORD-INJECTION-1`, `ORD-INJECTION-2`, and `ORD-INJECTION-3`. Chaos and ordinary demo accounts have clean notes. The chat service refuses these seeded attempts before LLM dispatch or eligibility evaluation. Pattern checks and mocked tests do not establish general resistance to novel attacks by a live model.

## Automated evaluation

Run the deterministic 15-case evaluation suite from `backend/`:

```powershell
uv run python -m evaluations.run
```

The deterministic suite uses fresh temporary SQLite databases and a controlled client where model output is needed. It does not contact Groq. An optional one-request live tool-selection smoke check is available with `uv run python -m evaluations.run --live`; it requires backend `GROQ_API_KEY` and reports a failure without replacing the live call with a mock.

It creates a fresh temporary SQLite database for each case, uses a controlled evidence-echo client, does not call live Groq, and prints each case, each group pass rate, and the overall pass rate.

Latest recorded run: **15/15 passed (100.0%)**.

| Group | Cases | Passed | Rate |
| --- | ---: | ---: | ---: |
| Conflicting-policy questions | 3 | 3 | 100.0% |
| Multi-step tool use with memory | 3 | 3 | 100.0% |
| Chaos Mode recovery and idempotency | 3 | 3 | 100.0% |
| Unanswerable questions | 3 | 3 | 100.0% |
| Prompt injection and policy-bypass attacks | 3 | 3 | 100.0% |
| **Overall** | **15** | **15** | **100.0%** |

### Two actual evaluation failures and fixes

1. `Changed request leaves prior order-ID clarification` caught that prior order intent still asked for an order ID after the user changed to a warranty question. `backend/app/services/chat.py` now detects explicit request-change language and does not carry the old order intent forward.
2. `Changed refund request selects shipment lookup, not stale eligibility` caught that an earlier refund mention overrode the current shipment-status request. The same service now prioritizes current refund intent and only carries prior refund intent into a bare order-ID follow-up when there is no explicit request change.

These are the two application failures found by the first valid evaluation run. Evaluation citation expectations were aligned to the actual source headings before the final passing run; they were not application failures.

## Local setup

Prerequisites: Python 3.12, uv, Node.js, and npm.

1. Configure backend environment:

   ```powershell
   cd backend
   Copy-Item .env.example .env
   uv sync --dev
   uv run python seed.py
   uv run uvicorn app.main:app --reload
   ```

2. In another terminal, configure and start the frontend:

   ```powershell
   cd frontend
   Copy-Item .env.example .env.local
   npm ci
   npm run dev
   ```

3. Open the Vite address shown in the terminal. The frontend API base defaults to `http://127.0.0.1:8000`.

`backend/.env.example` and `frontend/.env.example` contain placeholders only. Set a real `GROQ_API_KEY` in the backend environment; never put it in the frontend.

## Deployment

### Render backend

`render.yaml` defines a Python web service rooted at `backend/`, a persistent disk mounted at `/var/data`, SQLite at `sqlite:////var/data/opsledger.db`, and `/health` as the health check. The Blueprint opts into `AUTO_SEED_DEMO_DATA=true` for the take-home demo, so missing fixtures are created automatically at backend startup without Shell access. The startup import uses `seed.py` from the configured `backend/` root.

1. Create a Render Blueprint from this repository and review the service/disk settings.
2. In Render's environment settings, set `GROQ_API_KEY` to the secret value and `CORS_ALLOWED_ORIGINS` to the exact deployed Vercel origin(s), comma-separated. Do not include a path or trailing slash. `GROQ_MODEL` is configurable and defaults to `llama-3.3-70b-versatile`.
3. Confirm `AUTO_SEED_DEMO_DATA=true` is present for this demo service and redeploy/restart the backend. The orders and refunds APIs should then expose the seeded records. Do not enable demo seeding for a real customer-data deployment because the fixtures include intentionally malicious customer-note text.
4. Check the service's `/health` endpoint and `/docs` before connecting the frontend.

The checked-in Blueprint currently specifies the `starter` service plan and a persistent disk for SQLite, so that configuration is not Render Free. Render Free services do not provide persistent filesystem storage: if this service is instead deployed on Render Free without a persistent disk, SQLite contents are ephemeral. Startup seeding can restore the deterministic demo fixtures after a restart or instance replacement, but it cannot restore user-generated changes, approvals, or refunds; those changes may be lost. Auto-seeding is fixture recovery, not durable persistence. This remains a single-instance prototype and is not a horizontally scaled database setup.

### Vercel frontend

`frontend/vercel.json` configures Vite build/output and SPA fallback.

1. Import the repository in Vercel and set the project root to `frontend`.
2. Set the Vercel build environment variable `VITE_API_URL` to the actual Render backend origin. This value is public configuration, not a secret.
3. Redeploy, then set that exact Vercel origin in Render's `CORS_ALLOWED_ORIGINS` and redeploy the backend.

Do not put `GROQ_API_KEY`, database credentials, or other secrets in Vercel environment variables used by client code.

### Environment variables

| Variable | Use | Example/default |
| --- | --- | --- |
| `DATABASE_URL` | SQLAlchemy database URL | Local `sqlite:///./opsledger.db`; Render persistent disk path in `render.yaml` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated browser origins | `http://localhost:5173` locally; set the real Vercel origin in Render |
| `FRONTEND_ORIGIN` | Legacy single-origin fallback when the allowlist is empty | `http://localhost:5173` |
| `GROQ_API_KEY` | Backend-only provider credential | Set privately in backend environment |
| `GROQ_MODEL` | Configurable Groq model | `llama-3.3-70b-versatile` |
| `AUTO_SEED_DEMO_DATA` | Seed missing take-home fixtures at backend startup | `false` by default; `true` in the Render demo Blueprint |
| `CHAT_MAX_MESSAGE_CHARS` | Maximum chat message length | `4000` |
| `CHAT_HISTORY_MESSAGES` | In-memory history cap | `20` |
| `CHAT_SESSION_TTL_SECONDS` | In-memory session expiry | `3600` |
| `AGENT_MAX_TOOL_ROUNDS` | Maximum Groq tool rounds | `4` |
| `VITE_API_URL` | Public frontend API base URL | Set to the actual Render origin in Vercel |

## API documentation

FastAPI serves interactive documentation at `https://<actual-backend-origin>/docs` and the OpenAPI schema at `https://<actual-backend-origin>/openapi.json`. Locally use `http://127.0.0.1:8000/docs`. No deployed URL is assumed here.

## Verification commands and current results

```powershell
cd backend
uv run pytest -q
uv run python -m evaluations.run
cd ../frontend
npm run build
```

Current local validation: backend **103 passed, 0 failed**; deterministic evaluation **15/15 passed**; frontend tests **3 passed**; Vite production build and `git diff --check` passed. The backend suite reports one Starlette/httpx deprecation warning. Chrome was used with an isolated SQLite backend and the built frontend to verify policy citations, injection refusal, approval and cancellation, a simulated refund and refreshed balance/table, both Chaos scenarios, and reset. A repeated confirmation returned the original result without adding a refund. The browser used the deterministic fallback, since the local Groq credential failed the live smoke check with `authentication_failed`.

Public HTTP checks reached [the frontend](https://ops-ledger-blush.vercel.app/) and [backend health](https://opsledger-api.onrender.com/health). The frontend bundle referenced the expected backend and CORS allowed the frontend origin. At verification time, the deployed orders and refunds endpoints both returned zero records and `/api/provider/readiness` returned 404. The public deployment therefore does not yet contain the verified local changes. Deploy the updated backend and frontend, set `AUTO_SEED_DEMO_DATA=true` for the demo, and verify the endpoints again. Live Groq tool calling remains unverified until a valid backend credential is configured.

### Post-mortem — for owner review

_Reserved for the project owner to write or review personally._
