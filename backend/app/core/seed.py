import asyncio
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.security import get_password_hash
from app.models.category import Category
from app.models.enums import UserRole
from app.models.user import User

logger = logging.getLogger("supportops.seed")

DEFAULT_CATEGORIES = [
    {
        "name": "Billing & Refunds",
        "description": "Invoices, duplicate charges, VAT, and refund requests",
        "default_routing_team": "Billing",
    },
    {
        "name": "Security & Auth",
        "description": "SSO/SAML callbacks, 2FA/MFA tokens, and password resets",
        "default_routing_team": "Security",
    },
    {
        "name": "Technical Support",
        "description": "API errors, webhook timeouts, exports, and performance bugs",
        "default_routing_team": "Technical",
    },
    {
        "name": "Account Management",
        "description": "Workspace seats, permissions, and onboarding assistance",
        "default_routing_team": "General Support",
    },
]

DEFAULT_USERS = [
    {
        "email": "admin@supportops.io",
        "full_name": "SupportOps Admin",
        "role": UserRole.ADMIN,
        "team": "Operations",
        "password": "Password123!",
    },
    {
        "email": "billing.agent@supportops.io",
        "full_name": "Sam Billing",
        "role": UserRole.AGENT,
        "team": "Billing",
        "password": "Password123!",
    },
    {
        "email": "tech.agent@supportops.io",
        "full_name": "Alex Technical",
        "role": UserRole.AGENT,
        "team": "Technical",
        "password": "Password123!",
    },
    {
        "email": "customer@example.com",
        "full_name": "Elena Customer",
        "role": UserRole.CUSTOMER,
        "team": None,
        "password": "Password123!",
    },
]


async def seed_database(session_factory=AsyncSessionLocal) -> dict[str, int]:
    """Idempotently populate default categories and demo user accounts."""
    created_categories = 0
    created_users = 0

    async with session_factory() as db:  # type: AsyncSession
        for cat_data in DEFAULT_CATEGORIES:
            existing = await db.execute(select(Category).where(Category.name == cat_data["name"]))
            if existing.scalar_one_or_none() is None:
                db.add(Category(**cat_data, is_active=True))
                created_categories += 1

        for user_data in DEFAULT_USERS:
            existing = await db.execute(select(User).where(User.email == user_data["email"]))
            if existing.scalar_one_or_none() is None:
                db.add(
                    User(
                        email=user_data["email"],
                        hashed_password=get_password_hash(user_data["password"]),
                        full_name=user_data["full_name"],
                        role=user_data["role"],
                        team=user_data["team"],
                        is_active=True,
                    )
                )
                created_users += 1

        await db.commit()

    logger.info(f"Seed complete: {created_categories} categories, {created_users} users added")
    return {"created_categories": created_categories, "created_users": created_users}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(seed_database())
