import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token, get_password_hash
from app.models.enums import SuggestionStatus, UserRole
from app.models.user import User
from app.workers.worker import run_worker_iteration


async def _setup_ticket_with_ai_suggestion(client, async_db_engine, test_session: AsyncSession, fake_redis, suffix: str):
    cust = User(
        email=f"hitl_c_{suffix}@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="HITL Customer",
        role=UserRole.CUSTOMER,
    )
    agent = User(
        email=f"hitl_a_{suffix}@supportops.io",
        hashed_password=get_password_hash("Pass123456"),
        full_name="HITL Agent",
        role=UserRole.AGENT,
        team="Billing",
    )
    test_session.add_all([cust, agent])
    await test_session.commit()

    cust_token = create_access_token(str(cust.id), cust.role.value)
    agent_token = create_access_token(str(agent.id), agent.role.value)

    create_res = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "title": "Duplicate invoice charge",
            "description": "I was charged twice on my card today for Pro plan.",
        },
    )
    ticket_id = create_res.json()["id"]

    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )
    await run_worker_iteration(fake_redis, session_factory=session_factory)

    sugg_res = await client.get(
        f"/api/v1/tickets/{ticket_id}/suggestions",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    suggestion_id = sugg_res.json()[0]["id"]
    return ticket_id, suggestion_id, cust, cust_token, agent, agent_token


@pytest.mark.asyncio
async def test_approve_ai_suggestion_as_is_dispatches_message(
    client, async_db_engine, test_session: AsyncSession, fake_redis
):
    ticket_id, suggestion_id, _, cust_token, agent, agent_token = await _setup_ticket_with_ai_suggestion(
        client, async_db_engine, test_session, fake_redis, "approve"
    )
    agent_id = str(agent.id)

    # Customer cannot approve suggestions -> 403
    cust_attempt = await client.post(
        f"/api/v1/tickets/{ticket_id}/suggestions/{suggestion_id}/approve",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={},
    )
    assert cust_attempt.status_code == 403

    # Agent approves suggestion as-is
    approve_res = await client.post(
        f"/api/v1/tickets/{ticket_id}/suggestions/{suggestion_id}/approve",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={},
    )
    assert approve_res.status_code == 200
    body = approve_res.json()
    assert body["suggestion"]["status"] == SuggestionStatus.APPROVED.value
    assert body["suggestion"]["reviewed_by_id"] == agent_id
    assert body["ticket_status"] == "WAITING_CUSTOMER"
    assert body["dispatched_message"]["is_ai_generated"] is True
    assert body["dispatched_message"]["approved_by_id"] == agent_id

    # Double approval returns 409 Conflict (idempotency guard)
    dup_res = await client.post(
        f"/api/v1/tickets/{ticket_id}/suggestions/{suggestion_id}/approve",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={},
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "SUGGESTION_ALREADY_REVIEWED"

    # Customer now sees the approved message and agent assignment
    cust_detail = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert cust_detail.status_code == 200
    assert cust_detail.json()["assigned_agent_id"] == agent_id
    assert len(cust_detail.json()["messages"]) == 1


@pytest.mark.asyncio
async def test_edit_and_approve_ai_suggestion(
    client, async_db_engine, test_session: AsyncSession, fake_redis
):
    ticket_id, suggestion_id, _, cust_token, _, agent_token = await _setup_ticket_with_ai_suggestion(
        client, async_db_engine, test_session, fake_redis, "edit"
    )

    edited_text = "Hi there, I have confirmed the duplicate charge and issued refund #REF-9021."
    res = await client.post(
        f"/api/v1/tickets/{ticket_id}/suggestions/{suggestion_id}/approve",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"edited_response": edited_text, "new_status": "RESOLVED"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["suggestion"]["status"] == SuggestionStatus.EDITED_AND_APPROVED.value
    assert data["suggestion"]["edited_response"] == edited_text
    assert data["dispatched_message"]["body"] == edited_text
    assert data["ticket_status"] == "RESOLVED"

    # Customer sees the edited response
    cust_detail = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert cust_detail.json()["messages"][0]["body"] == edited_text


@pytest.mark.asyncio
async def test_reject_ai_suggestion_sends_nothing_to_customer(
    client, async_db_engine, test_session: AsyncSession, fake_redis
):
    ticket_id, suggestion_id, _, cust_token, _, agent_token = await _setup_ticket_with_ai_suggestion(
        client, async_db_engine, test_session, fake_redis, "reject"
    )

    reject_res = await client.post(
        f"/api/v1/tickets/{ticket_id}/suggestions/{suggestion_id}/reject",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"rejection_reason": "Tone was too generic; writing custom reply."},
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["status"] == SuggestionStatus.REJECTED.value
    assert "too generic" in reject_res.json()["rejection_reason"]

    # Zero messages visible to customer
    cust_detail = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert len(cust_detail.json()["messages"]) == 0
