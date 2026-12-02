# SupportOps — Project-Specific Interview Questions & Answers

## 1. Architecture & Background Processing

**Q1: Why didn't you call the LLM API directly inside `POST /api/v1/tickets`?**
- **Answer**: LLM inference plus RAG retrieval takes 2–12 seconds and depends on external HTTP endpoints prone to `429` rate limits and `503` outages. Running it synchronously inside the request handler blocks ASGI workers, degrades customer UX, and risks `504 Gateway Timeout` errors. Decoupling via Redis (`LPUSH supportops:ai_queue`) lets `POST /api/v1/tickets` return `201 Created` in milliseconds, enables independent horizontal scaling of API vs. worker pods, and provides retries with exponential backoff (`supportops:ai_delayed` sorted set) plus a Dead Letter Queue (`supportops:ai_dlq`).

**Q2: How do your delayed retries work in Redis without Celery?**
- **Answer**: Failed jobs are re-serialized with an incremented `attempt` counter and `last_error`, then inserted into a Redis Sorted Set (`ZADD supportops:ai_delayed`) where the score is `now + base_delay * 2^(attempt - 1)`. Before popping new work, the worker promotes any member with score `<= time.time()` via `ZRANGEBYSCORE` + `ZREM` + `LPUSH`. Once `attempt == max_retries`, the job moves to `supportops:ai_dlq` and the ticket's `ai_processing_status` is set to `FAILED` so agents can inspect and trigger `POST /tickets/{id}/reprocess-ai`.

---

## 2. AI Safety & Human-in-the-Loop (HITL) Governance

**Q3: How do you guarantee at multiple layers that the AI never sends unapproved responses to customers?**
- **Answer**: Defense in depth across three layers:
  1. **Service/Worker Isolation**: `ai_service.analyze_ticket` only writes to `ticket_ai_suggestions` (`status=PENDING_APPROVAL`) and never touches `ticket_messages`.
  2. **Database Constraint**: `TicketMessage` enforces `ck_hitl_ai_message_must_be_approved` (`(is_ai_generated = false) OR (is_internal = true) OR (approved_by_id IS NOT NULL)`), so even a buggy script or worker cannot insert a customer-facing AI message without a human reviewer's UUID.
  3. **API & Idempotency Guard**: Only `AGENT` or `ADMIN` roles can call `/suggestions/{id}/approve`, and `_get_pending_suggestion` returns `409 Conflict` if `status != PENDING_APPROVAL`, preventing duplicate message dispatch from double-clicks.

**Q4: Why store both `suggested_response` and `edited_response` on `TicketAISuggestion`?**
- **Answer**: Tracking `APPROVED` vs. `EDITED_AND_APPROVED` along with the exact human diff gives admins measurable AI quality telemetry (acceptance rate, edit rate, rejection reasons) and creates a high-signal feedback dataset for prompt tuning or model evaluation.

---

## 3. Backend Security, Performance & Data Integrity

**Q5: How do you prevent privilege escalation and data leaks across roles?**
- **Answer**:
  - Public `/auth/register` uses `UserRegister`, which omits `role` and hardcodes `UserRole.CUSTOMER` server-side.
  - Endpoints use composable `require_roles(...)` FastAPI dependencies.
  - `ticket_service.get_ticket_for_user` checks `ticket.customer_id == current_user.id` for customers and strips `is_internal=True` messages from customer responses.

**Q6: How did you handle Redis caching safely?**
- **Answer**: `GET /api/v1/categories` uses read-through caching in Redis (`supportops:categories:active`, 60s TTL) and invalidates the key on admin `POST` / `PATCH` mutations. Both cache helpers and `enqueue_ticket_processing` catch connection errors cleanly—so if Redis goes down temporarily, category reads fall back to SQL and ticket creation falls back to FastAPI `BackgroundTasks`.

**Q7: Why use `asyncpg` + `aiosqlite` with SQLAlchemy 2.0 `selectinload`?**
- **Answer**: Async I/O keeps the event loop non-blocking under concurrent requests. Because implicit lazy loading raises `MissingGreenlet` in async SQLAlchemy, relationships (`customer`, `assigned_agent`, `category`, `messages.sender`) are loaded explicitly via `selectinload(...)`, preventing N+1 query bugs as well.
