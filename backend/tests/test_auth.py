from datetime import timedelta
import pytest
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.enums import UserRole
from app.models.user import User


@pytest.mark.asyncio
async def test_register_customer_and_prevent_role_escalation(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "Alice@Example.com",
            "password": "StrongPassword123!",
            "full_name": "Alice Doe",
            "role": "ADMIN",  # Should be ignored; server enforces CUSTOMER
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "alice@example.com"
    assert data["role"] == "CUSTOMER"
    assert "hashed_password" not in data


@pytest.mark.asyncio
async def test_duplicate_email_registration_returns_409(client):
    payload = {
        "email": "dup@example.com",
        "password": "Password123!",
        "full_name": "Dup User",
    }
    first = await client.post("/api/v1/auth/register", json=payload)
    assert first.status_code == 201

    second = await client.post("/api/v1/auth/register", json=payload)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"


@pytest.mark.asyncio
async def test_login_and_me_endpoint(client):
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "bob@example.com",
            "password": "SecretPassword99",
            "full_name": "Bob Smith",
        },
    )

    # Wrong password -> 401
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    # Valid login -> 200 with JWT
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "SecretPassword99"},
    )
    assert login_res.status_code == 200
    token_data = login_res.json()
    assert token_data["token_type"] == "bearer"
    token = token_data["access_token"]

    # Access /me with token
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "bob@example.com"

    # Access /me without token -> 401
    unauth_res = await client.get("/api/v1/auth/me")
    assert unauth_res.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_rejected(client, test_session: AsyncSession):
    user = User(
        email="expired@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Expired User",
        role=UserRole.CUSTOMER,
    )
    test_session.add(user)
    await test_session.commit()

    expired_token = create_access_token(
        subject=str(user.id),
        role=user.role.value,
        expires_delta=timedelta(minutes=-5),
    )
    res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_inactive_user_blocked(client, test_session: AsyncSession):
    user = User(
        email="inactive@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Inactive User",
        role=UserRole.AGENT,
        is_active=False,
    )
    test_session.add(user)
    await test_session.commit()

    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "Pass123456"},
    )
    assert login_res.status_code == 403
    assert login_res.json()["error"]["code"] == "ACCOUNT_INACTIVE"


@pytest.mark.asyncio
async def test_rbac_require_roles_guard(client, test_session: AsyncSession):
    # Register temporary test route guarded by AGENT or ADMIN
    route_path = "/api/v1/_test-rbac-agent-only"
    if not any(getattr(r, "path", None) == route_path for r in app.routes):
        @app.get(route_path)
        async def _agent_only(user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN))):
            return {"ok": True, "role": user.role.value}

    customer = User(
        email="cust_rbac@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Customer RBAC",
        role=UserRole.CUSTOMER,
    )
    agent = User(
        email="agent_rbac@example.com",
        hashed_password=get_password_hash("Pass123456"),
        full_name="Agent RBAC",
        role=UserRole.AGENT,
    )
    test_session.add_all([customer, agent])
    await test_session.commit()

    cust_token = create_access_token(str(customer.id), customer.role.value)
    agent_token = create_access_token(str(agent.id), agent.role.value)

    # Customer should be forbidden (403)
    cust_res = await client.get(route_path, headers={"Authorization": f"Bearer {cust_token}"})
    assert cust_res.status_code == 403
    assert cust_res.json()["error"]["code"] == "INSUFFICIENT_PERMISSIONS"

    # Agent should succeed (200)
    agent_res = await client.get(route_path, headers={"Authorization": f"Bearer {agent_token}"})
    assert agent_res.status_code == 200
    assert agent_res.json()["role"] == "AGENT"
