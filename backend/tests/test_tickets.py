import uuid
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.category import Category
from app.models.enums import TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User


async def _create_user(session: AsyncSession, email: str, role: UserRole, name: str) -> tuple[User, str]:
    user = User(
        email=email,
        hashed_password=get_password_hash("Password123!"),
        full_name=name,
        role=role,
    )
    session.add(user)
    await session.flush()
    token = create_access_token(str(user.id), user.role.value)
    return user, token


@pytest.mark.asyncio
async def test_customer_create_and_list_own_tickets(client, test_session: AsyncSession):
    cust1, token1 = await _create_user(test_session, "c1@example.com", UserRole.CUSTOMER, "Customer One")
    cust2, token2 = await _create_user(test_session, "c2@example.com", UserRole.CUSTOMER, "Customer Two")
    category = Category(name="Billing", description="Billing questions", default_routing_team="Billing")
    test_session.add(category)
    await test_session.commit()

    # Customer 1 creates a ticket
    create_res = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {token1}"},
        json={
            "title": "Invoice shows wrong tax amount",
            "description": "My November invoice calculated 20% VAT instead of 10%.",
            "category_id": str(category.id),
        },
    )
    assert create_res.status_code == 201
    ticket_data = create_res.json()
    assert ticket_data["ticket_number"].startswith("SUP-")
    assert ticket_data["status"] == "OPEN"
    assert ticket_data["ai_processing_status"] == "PENDING"
    assert ticket_data["customer_id"] == str(cust1.id)

    # Customer 2 creates a ticket
    await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {token2}"},
        json={
            "title": "Unable to login via SSO",
            "description": "SAML redirect returns 500 error on workspace login.",
        },
    )

    # Customer 1 lists tickets -> only sees their own 1 ticket
    list_res = await client.get("/api/v1/tickets", headers={"Authorization": f"Bearer {token1}"})
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["customer_id"] == str(cust1.id)

    # Customer 2 tries to read Customer 1's ticket -> 403 Forbidden
    forbidden_res = await client.get(
        f"/api/v1/tickets/{ticket_data['id']}",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert forbidden_res.status_code == 403
    assert forbidden_res.json()["error"]["code"] == "TICKET_ACCESS_DENIED"


@pytest.mark.asyncio
async def test_ticket_creation_validation_and_missing_category(client, test_session: AsyncSession):
    _, token = await _create_user(test_session, "val@example.com", UserRole.CUSTOMER, "Val User")
    await test_session.commit()

    # Too short title & description -> 422
    bad_payload = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Hi", "description": "Short"},
    )
    assert bad_payload.status_code == 422
    assert bad_payload.json()["error"]["code"] == "VALIDATION_ERROR"

    # Non-existent category -> 404
    missing_cat = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "Valid ticket title",
            "description": "Valid detailed description of the issue.",
            "category_id": str(uuid.uuid4()),
        },
    )
    assert missing_cat.status_code == 404
    assert missing_cat.json()["error"]["code"] == "CATEGORY_NOT_FOUND"


@pytest.mark.asyncio
async def test_conversation_history_and_internal_note_isolation(client, test_session: AsyncSession):
    cust, cust_token = await _create_user(test_session, "conv_c@example.com", UserRole.CUSTOMER, "Conv Cust")
    agent, agent_token = await _create_user(test_session, "conv_a@supportops.io", UserRole.AGENT, "Conv Agent")
    await test_session.commit()

    create_res = await client.post(
        "/api/v1/tickets",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "title": "API webhook retries failing",
            "description": "Webhooks are timing out after 3 seconds on our staging endpoint.",
        },
    )
    ticket_id = create_res.json()["id"]

    # Customer cannot post internal note -> 403
    cust_internal = await client.post(
        f"/api/v1/tickets/{ticket_id}/messages",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"body": "Sneaky internal note", "is_internal": True},
    )
    assert cust_internal.status_code == 403

    # Agent posts an internal note -> 201
    agent_note = await client.post(
        f"/api/v1/tickets/{ticket_id}/messages",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"body": "Internal: check customer webhook timeout logs", "is_internal": True},
    )
    assert agent_note.status_code == 201

    # Agent posts a public reply -> 201 & ticket transitions OPEN -> WAITING_CUSTOMER
    agent_reply = await client.post(
        f"/api/v1/tickets/{ticket_id}/messages",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"body": "Could you share your webhook endpoint URL?", "is_internal": False},
    )
    assert agent_reply.status_code == 201

    # Customer fetches ticket -> sees ONLY the public reply, NOT the internal note!
    cust_detail = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert cust_detail.status_code == 200
    assert cust_detail.json()["status"] == "WAITING_CUSTOMER"
    assert len(cust_detail.json()["messages"]) == 1
    assert cust_detail.json()["messages"][0]["is_internal"] is False

    # Agent fetches ticket -> sees BOTH messages!
    agent_detail = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert agent_detail.status_code == 200
    assert len(agent_detail.json()["messages"]) == 2

    # Customer replies -> transitions WAITING_CUSTOMER -> OPEN (since unassigned)
    cust_reply = await client.post(
        f"/api/v1/tickets/{ticket_id}/messages",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"body": "Here is the URL: https://api.example.com/hook", "is_internal": False},
    )
    assert cust_reply.status_code == 201

    cust_detail_after = await client.get(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert cust_detail_after.json()["status"] == "OPEN"


@pytest.mark.asyncio
async def test_reply_to_closed_ticket_rejected(client, test_session: AsyncSession):
    cust, cust_token = await _create_user(test_session, "closed_c@example.com", UserRole.CUSTOMER, "Closed Cust")
    ticket = Ticket(
        ticket_number="SUP-9999",
        title="Closed ticket",
        description="Already resolved and closed.",
        status=TicketStatus.CLOSED,
        customer_id=cust.id,
    )
    test_session.add(ticket)
    await test_session.commit()

    res = await client.post(
        f"/api/v1/tickets/{ticket.id}/messages",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"body": "Trying to reply to closed ticket"},
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "TICKET_CLOSED"
