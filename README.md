# SupportOps — AI Customer Support Automation Platform

SupportOps is a full-stack, AI-assisted customer support and ticket automation system built with **FastAPI**, **PostgreSQL**, **Redis**, **Background Workers**, **React**, and **Docker**.

It enforces a strict **Human-in-the-Loop (HITL)** governance model: background AI workers classify tickets, detect priority, retrieve relevant Knowledge Base articles, summarize issues, and draft responses—while **human agents** must review, optionally edit, and explicitly approve every AI response before it is sent to a customer.

---

## 1. Architecture Diagram

```mermaid
flowchart TD
    subgraph Clients["Frontend (React + Vite / Nginx)"]
        CP["Customer Portal"]
        AW["Agent Workspace"]
        AC["Admin Console"]
    end

    subgraph API["FastAPI REST API"]
        Auth["JWT Auth & RBAC"]
        Tickets["Ticket & Approval Endpoints"]
        Admin["Admin & Telemetry Endpoints"]
    end

    subgraph Persistence["State & Messaging"]
        PG[("PostgreSQL 16<br/>Users, Tickets, Messages, AI Suggestions, Audit Logs")]
        Redis[("Redis 7<br/>AI Queue, Delayed Backoff ZSET, DLQ & Cache")]
    end

    subgraph WorkerTier["Async Worker Tier"]
        Worker["Background AI Worker<br/>(python -m app.workers.worker)"]
        RAG["KB Retrieval (rag_service)"]
        LLM["LLM Triage (mock / OpenAI / Gemini)"]
    end

    CP -->|"Submit Ticket / Reply"| API
    AW -->|"Search, Assign, Approve/Edit/Reject"| API
    AC -->|"Analytics, Queue Monitor, Users & Categories"| API

    API -->|"Persist & Audit"| PG
    API -->|"LPUSH supportops:ai_queue"| Redis
    API <-->|"Read-Through Category Cache"| Redis

    Redis -->|"BRPOP Job"| Worker
    Worker --> RAG
    Worker --> LLM
    Worker -->|"Save Quarantined Draft (PENDING_APPROVAL)"| PG
    Worker -->|"On Error: Exponential Backoff -> DLQ"| Redis
```

---

## 2. Tech Stack

- **Backend**: Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic
- **Database**: PostgreSQL 16 (production/Docker), SQLite + `aiosqlite` (fast local dev/tests)
- **Queue & Cache**: Redis 7 (active job queue, sorted-set delayed retries, Dead Letter Queue, category cache)
- **AI / RAG**: Configurable `mock`, `openai`, or `gemini` provider with Knowledge Base retrieval and structured JSON validation
- **Frontend**: React 18, Vite 5, Nginx reverse proxy
- **Testing**: `pytest`, `pytest-asyncio`, `httpx` (`ASGITransport`)
- **Containers**: Docker & Docker Compose

---

## 3. Database Schema & HITL Guardrail

Core tables managed via Alembic (`backend/alembic/versions/`):
- `users`: UUID PK, unique `email`, `hashed_password`, `role` (`CUSTOMER`, `AGENT`, `ADMIN`), optional routing `team`, `is_active`.
- `categories`: `name`, `description`, `default_routing_team`, `is_active`.
- `tickets`: `ticket_number` (`SUP-1001`), `title`, `description`, `status` (`OPEN`, `IN_PROGRESS`, `WAITING_CUSTOMER`, `RESOLVED`, `CLOSED`), `priority` (`LOW`, `MEDIUM`, `HIGH`, `URGENT`), `ai_processing_status` (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`), links to `customer_id`, `assigned_agent_id`, `category_id`.
- `ticket_messages`: Conversation thread with `is_internal`, `is_ai_generated`, and `approved_by_id`.
  - **Database-Level HITL Constraint**: `ck_hitl_ai_message_must_be_approved` enforces `(is_ai_generated = false) OR (is_internal = true) OR (approved_by_id IS NOT NULL)`.
- `ticket_ai_suggestions`: Quarantined AI predictions (`predicted_category`, `predicted_priority`, `confidence_score`, `summary`, `suggested_routing`, `suggested_response`, `retrieved_sources`, `status`, `edited_response`, `rejection_reason`, `reviewed_by_id`).
- `audit_logs`: Immutable compliance trail (`action`, `user_id`, `ticket_id`, `old_state`, `new_state`, `ip_address`).

---

## 4. API Documentation

Interactive OpenAPI/Swagger docs are served at `/api/v1/docs` and ReDoc at `/api/v1/redoc`.

| Group | Method & Path | Role | Purpose |
| :--- | :--- | :--- | :--- |
| **Health** | `GET /health`, `GET /api/v1/health` | Public | Service health check |
| **Auth** | `POST /api/v1/auth/register` | Public | Register a new `CUSTOMER` account |
| **Auth** | `POST /api/v1/auth/login` | Public | Authenticate and receive Bearer JWT |
| **Auth** | `GET /api/v1/auth/me` | Any | Get current authenticated profile |
| **Tickets** | `POST /api/v1/tickets` | Any | Create ticket and enqueue AI job |
| **Tickets** | `GET /api/v1/tickets` | Any | List/filter/search tickets (customers see own) |
| **Tickets** | `GET /api/v1/tickets/{id}` | Any | View ticket detail & thread (internal notes hidden from customers) |
| **Tickets** | `POST /api/v1/tickets/{id}/messages` | Any | Post public reply or internal note (Agent/Admin) |
| **Tickets** | `PATCH /api/v1/tickets/{id}` | Agent/Admin | Update status, priority, or category |
| **Tickets** | `POST /api/v1/tickets/{id}/assign` | Agent/Admin | Assign or unassign ticket |
| **Tickets** | `GET /api/v1/tickets/agents` | Agent/Admin | List active agents for assignment |
| **AI & HITL** | `POST /api/v1/tickets/{id}/reprocess-ai` | Agent/Admin | Re-enqueue ticket for AI analysis |
| **AI & HITL** | `GET /api/v1/tickets/{id}/suggestions` | Agent/Admin | View quarantined AI classification, KB sources & draft |
| **AI & HITL** | `POST /api/v1/tickets/{id}/suggestions/{sid}/approve` | Agent/Admin | Approve (or edit & approve) AI draft and send to customer |
| **AI & HITL** | `POST /api/v1/tickets/{id}/suggestions/{sid}/reject` | Agent/Admin | Reject AI draft with feedback without messaging customer |
| **Categories** | `GET /api/v1/categories` | Any | List support categories (Redis cached) |
| **Categories** | `POST /api/v1/categories`, `PATCH /api/v1/categories/{id}` | Admin | Create or update categories & routing teams |
| **Admin** | `GET / POST / PATCH /api/v1/admin/users` | Admin | Manage agent and admin accounts |
| **Admin** | `GET /api/v1/admin/analytics` | Admin | Ticket volume, status, priority & HITL decision stats |
| **Admin** | `GET /api/v1/admin/ai-queue` | Admin | Live Redis queue, delayed retry & DLQ telemetry |
| **Admin** | `GET /api/v1/admin/audit-logs` | Admin | Inspect immutable audit logs |

---

## 5. Deployment & Running Locally

### Option A: Docker Compose (Recommended Full Stack)

Starts **PostgreSQL 16**, **Redis 7**, **FastAPI API**, **Background AI Worker**, and **React/Nginx Frontend**:

```bash
docker compose up --build
```

- **Frontend UI**: `http://localhost:3000`
- **Backend API & Swagger Docs**: `http://localhost:8000/api/v1/docs`

Demo seeded accounts (password `Password123!`):
- Admin: `admin@supportops.io`
- Billing Agent: `billing.agent@supportops.io`
- Tech Agent: `tech.agent@supportops.io`
- Customer: `customer@example.com`

To use a real LLM provider instead of the built-in deterministic `mock` mode, set environment variables before `docker compose up`:
```bash
LLM_PROVIDER=openai OPENAI_API_KEY=sk-... docker compose up --build
# or
LLM_PROVIDER=gemini GEMINI_API_KEY=AIza... LLM_MODEL=gemini-2.0-flash docker compose up --build
```

### Option B: Local Development (Without Docker)

1. **Backend API**:
   ```bash
   cd backend
   .venv\Scripts\activate
   alembic upgrade head
   python -m app.core.seed
   uvicorn app.main:app --reload --port 8000
   ```
2. **Background Worker** (optional if Redis is running locally; API falls back to `BackgroundTasks` if Redis is offline):
   ```bash
   cd backend
   .venv\Scripts\activate
   python -m app.workers.worker
   ```
3. **Frontend Dev Server**:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open `http://localhost:5173`.

---

## 6. Running Tests

```bash
backend\.venv\Scripts\python.exe -m pytest backend/tests -v
```

---

## 7. License

This project is licensed under the [MIT License](LICENSE).
