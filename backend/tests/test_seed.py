import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.seed import DEFAULT_CATEGORIES, DEFAULT_USERS, seed_database
from app.models.category import Category
from app.models.user import User


@pytest.mark.asyncio
async def test_seed_database_is_idempotent(async_db_engine, test_session: AsyncSession):
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )

    first = await seed_database(session_factory=session_factory)
    assert first["created_categories"] == len(DEFAULT_CATEGORIES)
    assert first["created_users"] == len(DEFAULT_USERS)

    # Running a second time must insert 0 duplicates
    second = await seed_database(session_factory=session_factory)
    assert second["created_categories"] == 0
    assert second["created_users"] == 0

    cat_count = (await test_session.execute(select(func.count(Category.id)))).scalar_one()
    user_count = (await test_session.execute(select(func.count(User.id)))).scalar_one()
    assert cat_count == len(DEFAULT_CATEGORIES)
    assert user_count == len(DEFAULT_USERS)
