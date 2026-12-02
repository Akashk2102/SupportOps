import time
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token, get_password_hash
from app.models.enums import AIProcessingStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User
from app.workers.queue import (
    AI_DELAYED_ZSET_KEY,
    AI_DLQ_KEY,
    AI_QUEUE_KEY,
    enqueue_ticket_processing,
    promote_due_delayed_jobs,
)
from app.workers.worker import run_worker_iteration


@pytest.mark.asyncio
async def test_ticket_creation_enqueues_redis_job_and_worker_processes_it(
    client, async_db_engine, test_session: AsyncSession, fake_redis
):
    customer = User(
        email="worker_cust@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Worker Customer",
        role=UserRole.CUSTOMER,
    )
    admin = User(
        email="worker_admin@supportops.io",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Worker Admin",
        role=UserRole.ADMIN,
    )
    test_session.add_all([customer, admin])
    await test_session.commit()

    cust_token = create_access_token(str(customer.id), customer.role.value)
    admin_token = create_access_token(str(admin.id), admin.role.value)

    # Creating a ticket enqueues 1 job on supportops:ai_queue
    res = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "title": "Payment webhook failed",
            "description": "Stripe webhook returned 500 during checkout.",
        },
    )
    assert res.status_code == 201
    ticket_id = res.json()["id"]
    assert res.json()["ai_processing_status"] == "PENDING"
    assert await fake_redis.llen(AI_QUEUE_KEY) == 1

    # Admin queue endpoint reflects 1 queued job
    q_stats = await client.get(
        "/api/v1/admin/ai-queue", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert q_stats.status_code == 200
    assert q_stats.json()["queue"]["queued"] == 1
    assert q_stats.json()["queue"]["redis_connected"] is True

    # Run 1 worker iteration against the test session factory
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )
    handled = await run_worker_iteration(fake_redis, session_factory=session_factory)
    assert handled is True
    assert await fake_redis.llen(AI_QUEUE_KEY) == 0

    # Verify ticket status moved to COMPLETED
    test_session.expire_all()
    refreshed = (
        await test_session.execute(select(Ticket).where(Ticket.ticket_number == res.json()["ticket_number"]))
    ).scalar_one()
    assert refreshed.ai_processing_status == AIProcessingStatus.COMPLETED


@pytest.mark.asyncio
async def test_worker_retries_with_backoff_and_routes_to_dlq(
    async_db_engine, test_session: AsyncSession, fake_redis
):
    customer = User(
        email="retry_cust@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Retry Customer",
        role=UserRole.CUSTOMER,
    )
    test_session.add(customer)
    await test_session.flush()

    ticket = Ticket(
        ticket_number="SUP-5001",
        title="Flaky LLM test",
        description="Simulate transient AI provider outage.",
        customer_id=customer.id,
    )
    test_session.add(ticket)
    await test_session.commit()

    await enqueue_ticket_processing(ticket.id, redis_client=fake_redis)
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def always_failing_processor(db, t):
        raise RuntimeError("LLM provider 429 rate limit")

    # Attempt 1 -> fails and moves to delayed retry set
    await run_worker_iteration(
        fake_redis, session_factory=session_factory, ai_processor=always_failing_processor
    )
    assert await fake_redis.zcard(AI_DELAYED_ZSET_KEY) == 1
    assert await fake_redis.llen(AI_DLQ_KEY) == 0

    # Fast-forward time to promote attempt 2 -> fails and moves to delayed retry set
    await promote_due_delayed_jobs(fake_redis, now_ts=time.time() + 60)
    await run_worker_iteration(
        fake_redis, session_factory=session_factory, ai_processor=always_failing_processor
    )
    assert await fake_redis.zcard(AI_DELAYED_ZSET_KEY) == 1
    assert await fake_redis.llen(AI_DLQ_KEY) == 0

    # Fast-forward time to promote attempt 3 (max_retries=3) -> fails and lands in DLQ
    await promote_due_delayed_jobs(fake_redis, now_ts=time.time() + 120)
    await run_worker_iteration(
        fake_redis, session_factory=session_factory, ai_processor=always_failing_processor
    )
    assert await fake_redis.zcard(AI_DELAYED_ZSET_KEY) == 0
    assert await fake_redis.llen(AI_DLQ_KEY) == 1

    # Ticket status should be FAILED
    ticket_id = ticket.id
    test_session.expire_all()
    refreshed = (
        await test_session.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one()
    assert refreshed.ai_processing_status == AIProcessingStatus.FAILED


@pytest.mark.asyncio
async def test_reprocess_ai_and_redis_unavailable_graceful_fallback(
    client, test_session: AsyncSession, fake_redis
):
    customer = User(
        email="reproc_c@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Reproc Cust",
        role=UserRole.CUSTOMER,
    )
    agent = User(
        email="reproc_a@supportops.io",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Reproc Agent",
        role=UserRole.AGENT,
    )
    test_session.add_all([customer, agent])
    await test_session.flush()

    ticket = Ticket(
        ticket_number="SUP-5002",
        title="Failed AI ticket",
        description="Needs reprocessing by agent.",
        customer_id=customer.id,
        ai_processing_status=AIProcessingStatus.FAILED,
    )
    test_session.add(ticket)
    await test_session.commit()

    agent_token = create_access_token(str(agent.id), agent.role.value)
    res = await client.post(
        f"/api/v1/tickets/{ticket.id}/reprocess-ai",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert res.status_code == 200
    assert res.json()["ai_processing_status"] == "PENDING"
    assert await fake_redis.llen(AI_QUEUE_KEY) == 1

    # Verify enqueue returns False instead of raising when Redis raises an error
    class BrokenRedis:
        async def lpush(self, *_args):
            raise ConnectionError("Redis offline")

    assert await enqueue_ticket_processing(ticket.id, redis_client=BrokenRedis()) is False
