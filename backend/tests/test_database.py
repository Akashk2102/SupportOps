import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models import (
    AIProcessingStatus,
    AuditLog,
    Category,
    SuggestionStatus,
    Ticket,
    TicketAISuggestion,
    TicketMessage,
    TicketPriority,
    TicketStatus,
    User,
    UserRole,
)


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest.mark.asyncio
async def test_create_ticket_graph_and_relationships(db_session: AsyncSession):
    customer = User(
        email="alice@example.com",
        hashed_password="hashed_pw",
        full_name="Alice Customer",
        role=UserRole.CUSTOMER,
    )
    agent = User(
        email="bob@supportops.io",
        hashed_password="hashed_pw",
        full_name="Bob Agent",
        role=UserRole.AGENT,
        team="Billing",
    )
    category = Category(
        name="Billing & Refunds",
        description="Invoices, duplicate charges, and refund requests",
        default_routing_team="Billing",
    )
    db_session.add_all([customer, agent, category])
    await db_session.flush()

    ticket = Ticket(
        ticket_number="SUP-1001",
        title="Charged twice for monthly plan",
        description="My card shows two charges of $49 on Nov 29.",
        status=TicketStatus.OPEN,
        priority=TicketPriority.HIGH,
        ai_processing_status=AIProcessingStatus.COMPLETED,
        customer_id=customer.id,
        assigned_agent_id=agent.id,
        category_id=category.id,
    )
    db_session.add(ticket)
    await db_session.flush()

    suggestion = TicketAISuggestion(
        ticket_id=ticket.id,
        predicted_category="Billing & Refunds",
        predicted_priority="HIGH",
        confidence_score=0.94,
        summary="Customer reports duplicate $49 charge.",
        suggested_response="Hi Alice, I'm sorry for the duplicate charge. I have initiated a refund.",
        suggested_routing="Billing",
        retrieved_sources=[{"title": "Refund Policy", "snippet": "Duplicate charges are refunded within 3-5 days."}],
        status=SuggestionStatus.PENDING_APPROVAL,
        model_name="mock-v1",
    )
    audit = AuditLog(
        user_id=customer.id,
        ticket_id=ticket.id,
        action="TICKET_CREATED",
        new_state={"status": "OPEN", "priority": "HIGH"},
    )
    db_session.add_all([suggestion, audit])
    await db_session.commit()

    fetched = (
        await db_session.execute(select(Ticket).where(Ticket.ticket_number == "SUP-1001"))
    ).scalar_one()
    assert fetched.title == "Charged twice for monthly plan"
    assert fetched.customer_id == customer.id
    assert fetched.assigned_agent_id == agent.id


@pytest.mark.asyncio
async def test_hitl_constraint_blocks_unapproved_ai_customer_message(db_session: AsyncSession):
    customer = User(
        email="carol@example.com",
        hashed_password="hashed_pw",
        full_name="Carol Customer",
        role=UserRole.CUSTOMER,
    )
    agent = User(
        email="dave@supportops.io",
        hashed_password="hashed_pw",
        full_name="Dave Agent",
        role=UserRole.AGENT,
    )
    db_session.add_all([customer, agent])
    await db_session.flush()

    ticket = Ticket(
        ticket_number="SUP-1002",
        title="Cannot reset password",
        description="Reset link expires immediately.",
        customer_id=customer.id,
    )
    db_session.add(ticket)
    await db_session.flush()

    # Attempt to insert an AI-generated customer-facing message WITHOUT human approval
    unapproved_msg = TicketMessage(
        ticket_id=ticket.id,
        sender_id=agent.id,
        body="Auto-sent AI reply without approval",
        is_internal=False,
        is_ai_generated=True,
        approved_by_id=None,
    )
    db_session.add(unapproved_msg)

    with pytest.raises(IntegrityError):
        await db_session.flush()

    await db_session.rollback()

    # Now insert with explicit human approval -> should succeed
    approved_msg = TicketMessage(
        ticket_id=ticket.id,
        sender_id=agent.id,
        body="Approved AI reply sent after agent review",
        is_internal=False,
        is_ai_generated=True,
        approved_by_id=agent.id,
    )
    db_session.add(approved_msg)
    await db_session.commit()

    assert approved_msg.id is not None
