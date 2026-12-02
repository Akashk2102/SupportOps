import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User


async def _seed_staff_and_customer(session: AsyncSession):
    admin = User(
        email="admin@supportops.io",
        hashed_password=get_password_hash("AdminPass123!"),
        full_name="Admin User",
        role=UserRole.ADMIN,
    )
    agent1 = User(
        email="agent1@supportops.io",
        hashed_password=get_password_hash("AgentPass123!"),
        full_name="Agent Alpha",
        role=UserRole.AGENT,
        team="Technical",
    )
    agent2 = User(
        email="agent2@supportops.io",
        hashed_password=get_password_hash("AgentPass123!"),
        full_name="Agent Beta",
        role=UserRole.AGENT,
        team="Billing",
    )
    customer = User(
        email="cust@example.com",
        hashed_password=get_password_hash("CustPass123!"),
        full_name="Customer One",
        role=UserRole.CUSTOMER,
    )
    session.add_all([admin, agent1, agent2, customer])
    await session.commit()

    return {
        "admin": (admin, create_access_token(str(admin.id), admin.role.value)),
        "agent1": (agent1, create_access_token(str(agent1.id), agent1.role.value)),
        "agent2": (agent2, create_access_token(str(agent2.id), agent2.role.value)),
        "customer": (customer, create_access_token(str(customer.id), customer.role.value)),
    }


@pytest.mark.asyncio
async def test_agent_search_filter_assign_and_update_tickets(client, test_session: AsyncSession):
    users = await _seed_staff_and_customer(test_session)
    cust, cust_token = users["customer"]
    agent1, agent1_token = users["agent1"]
    agent2, _ = users["agent2"]

    t1 = Ticket(
        ticket_number="SUP-2001",
        title="Database timeout on export",
        description="CSV export fails after 30s with 504 gateway timeout.",
        status=TicketStatus.OPEN,
        priority=TicketPriority.URGENT,
        customer_id=cust.id,
    )
    t2 = Ticket(
        ticket_number="SUP-2002",
        title="Billing invoice PDF missing",
        description="Cannot download October invoice from billing page.",
        status=TicketStatus.OPEN,
        priority=TicketPriority.LOW,
        customer_id=cust.id,
        assigned_agent_id=agent2.id,
    )
    test_session.add_all([t1, t2])
    await test_session.commit()

    # Search by keyword 'timeout'
    search_res = await client.get(
        "/api/v1/tickets?q=timeout",
        headers={"Authorization": f"Bearer {agent1_token}"},
    )
    assert search_res.status_code == 200
    assert search_res.json()["total"] == 1
    assert search_res.json()["items"][0]["ticket_number"] == "SUP-2001"

    # Filter unassigned_only=true
    unassigned_res = await client.get(
        "/api/v1/tickets?unassigned_only=true",
        headers={"Authorization": f"Bearer {agent1_token}"},
    )
    assert unassigned_res.status_code == 200
    assert unassigned_res.json()["total"] == 1
    assert unassigned_res.json()["items"][0]["id"] == str(t1.id)

    # Customer cannot update or assign tickets -> 403
    cust_patch = await client.patch(
        f"/api/v1/tickets/{t1.id}",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"priority": "LOW"},
    )
    assert cust_patch.status_code == 403

    # Cannot assign ticket to a CUSTOMER -> 400
    bad_assign = await client.post(
        f"/api/v1/tickets/{t1.id}/assign",
        headers={"Authorization": f"Bearer {agent1_token}"},
        json={"agent_id": str(cust.id)},
    )
    assert bad_assign.status_code == 400
    assert bad_assign.json()["error"]["code"] == "INVALID_ASSIGNEE_ROLE"

    # Agent assigns t1 to agent1 -> status transitions OPEN -> IN_PROGRESS
    assign_res = await client.post(
        f"/api/v1/tickets/{t1.id}/assign",
        headers={"Authorization": f"Bearer {agent1_token}"},
        json={"agent_id": str(agent1.id)},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["assigned_agent_id"] == str(agent1.id)
    assert assign_res.json()["status"] == "IN_PROGRESS"

    # Filter assigned_to_me=true for agent1
    mine_res = await client.get(
        "/api/v1/tickets?assigned_to_me=true",
        headers={"Authorization": f"Bearer {agent1_token}"},
    )
    assert mine_res.status_code == 200
    assert mine_res.json()["total"] == 1
    assert mine_res.json()["items"][0]["id"] == str(t1.id)

    # Agent updates t1 status to RESOLVED
    patch_res = await client.patch(
        f"/api/v1/tickets/{t1.id}",
        headers={"Authorization": f"Bearer {agent1_token}"},
        json={"status": "RESOLVED"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "RESOLVED"


@pytest.mark.asyncio
async def test_admin_categories_users_analytics_and_rbac(client, test_session: AsyncSession):
    users = await _seed_staff_and_customer(test_session)
    _, admin_token = users["admin"]
    _, agent1_token = users["agent1"]
    cust, cust_token = users["customer"]

    # Non-admin blocked from admin endpoints and category creation
    assert (
        await client.get("/api/v1/admin/analytics", headers={"Authorization": f"Bearer {agent1_token}"})
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/categories",
            headers={"Authorization": f"Bearer {agent1_token}"},
            json={"name": "Unauthorized Cat"},
        )
    ).status_code == 403

    # Admin creates a category
    cat_res = await client.post(
        "/api/v1/categories",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "name": "Security & Auth",
            "description": "SSO, 2FA, and access issues",
            "default_routing_team": "Security",
        },
    )
    assert cat_res.status_code == 201
    cat_id = cat_res.json()["id"]

    # Customer can list active categories
    cust_cats = await client.get("/api/v1/categories", headers={"Authorization": f"Bearer {cust_token}"})
    assert cust_cats.status_code == 200
    assert len(cust_cats.json()) == 1

    # Admin creates a new agent
    new_agent = await client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": "agent3@supportops.io",
            "password": "StrongPassword123!",
            "full_name": "Agent Gamma",
            "role": "AGENT",
            "team": "Security",
        },
    )
    assert new_agent.status_code == 201
    assert new_agent.json()["team"] == "Security"

    # Admin checks analytics & audit logs
    import uuid
    t = Ticket(
        ticket_number="SUP-3001",
        title="2FA token not accepted",
        description="Authenticator app codes fail during login.",
        customer_id=cust.id,
        category_id=uuid.UUID(cat_id),
    )
    test_session.add(t)
    await test_session.commit()

    analytics = await client.get(
        "/api/v1/admin/analytics", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert analytics.status_code == 200
    data = analytics.json()
    assert data["total_tickets"] == 1
    assert data["unassigned_count"] == 1
    assert data["by_status"]["OPEN"] == 1

    logs = await client.get(
        "/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert logs.status_code == 200
    actions = [entry["action"] for entry in logs.json()]
    assert "CATEGORY_CREATED" in actions
    assert "ADMIN_USER_CREATED" in actions
