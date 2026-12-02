import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token, get_password_hash
from app.models.category import Category
from app.models.enums import AIProcessingStatus, SuggestionStatus, TicketPriority, UserRole
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.models.user import User
from app.services.ai_service import _strip_json_fences
from app.services.rag_service import retrieve_relevant_articles
from app.workers.worker import run_worker_iteration


def test_rag_retrieves_relevant_kb_articles():
    billing_hits = retrieve_relevant_articles("I was charged twice on my card and need a refund")
    assert len(billing_hits) >= 1
    assert billing_hits[0]["title"] == "Duplicate Charge & Refund Policy"
    assert billing_hits[0]["routing_team"] == "Billing"

    sso_hits = retrieve_relevant_articles("SAML SSO login throws 500 error")
    assert len(sso_hits) >= 1
    assert "SSO" in sso_hits[0]["title"]


def test_strip_json_fences():
    wrapped = '```json\n{"predicted_category": "Billing"}\n```'
    assert _strip_json_fences(wrapped) == '{"predicted_category": "Billing"}'


@pytest.mark.asyncio
async def test_end_to_end_ai_triage_quarantines_suggestion_without_auto_sending(
    client, async_db_engine, test_session: AsyncSession, fake_redis
):
    customer = User(
        email="ai_cust@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Elena Rostova",
        role=UserRole.CUSTOMER,
    )
    billing_agent = User(
        email="billing_agent@supportops.io",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Sam Billing",
        role=UserRole.AGENT,
        team="Billing",
    )
    billing_cat = Category(
        name="Billing & Refunds",
        description="Charges, invoices, and refunds",
        default_routing_team="Billing",
    )
    test_session.add_all([customer, billing_agent, billing_cat])
    await test_session.commit()
    billing_cat_id = billing_cat.id

    cust_token = create_access_token(str(customer.id), customer.role.value)
    agent_token = create_access_token(str(billing_agent.id), billing_agent.role.value)

    # Customer submits a duplicate charge ticket without selecting category or priority
    create_res = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "title": "Charged twice on monthly invoice",
            "description": "My credit card shows two duplicate charges of $99 today.",
        },
    )
    assert create_res.status_code == 201
    ticket_id = create_res.json()["id"]

    # Run background worker iteration (executes RAG + LLM triage)
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )
    handled = await run_worker_iteration(fake_redis, session_factory=session_factory)
    assert handled is True

    # Verify ticket was enriched (category linked, priority elevated to HIGH, AI status COMPLETED)
    test_session.expire_all()
    ticket = (
        await test_session.execute(select(Ticket).where(Ticket.ticket_number == create_res.json()["ticket_number"]))
    ).scalar_one()
    assert ticket.ai_processing_status == AIProcessingStatus.COMPLETED
    assert ticket.category_id == billing_cat_id
    assert ticket.priority == TicketPriority.HIGH

    # CRITICAL HITL CHECK: Zero customer-facing messages auto-created!
    msgs = (
        await test_session.execute(select(TicketMessage).where(TicketMessage.ticket_id == ticket.id))
    ).scalars().all()
    assert len(msgs) == 0

    # Customer MUST NOT see AI suggestions -> 403
    cust_sugg = await client.get(
        f"/api/v1/tickets/{ticket_id}/suggestions",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert cust_sugg.status_code == 403

    # Agent fetches AI suggestions -> sees grounded draft in PENDING_APPROVAL
    agent_sugg = await client.get(
        f"/api/v1/tickets/{ticket_id}/suggestions",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert agent_sugg.status_code == 200
    suggestions = agent_sugg.json()
    assert len(suggestions) == 1
    s = suggestions[0]
    assert s["status"] == SuggestionStatus.PENDING_APPROVAL.value
    assert s["predicted_category"] == "Billing & Refunds"
    assert s["predicted_priority"] == "HIGH"
    assert "Sam Billing" in s["suggested_routing"]
    assert len(s["retrieved_sources"]) >= 1
    assert "Hi Elena" in s["suggested_response"]
