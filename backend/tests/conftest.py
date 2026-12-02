import time
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.redis_client import set_redis_client
from app.main import app


class FakeAsyncRedis:
    """In-memory async Redis stub for fast, deterministic unit/integration tests."""

    def __init__(self):
        self.kv: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    async def get(self, key: str):
        return self.kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None):
        self.kv[key] = value
        return True

    async def delete(self, key: str):
        return 1 if self.kv.pop(key, None) is not None else 0

    async def lpush(self, key: str, *values: str):
        lst = self.lists.setdefault(key, [])
        for val in values:
            lst.insert(0, val)
        return len(lst)

    async def brpop(self, key: str, timeout: int = 0):
        lst = self.lists.get(key, [])
        if not lst:
            return None
        return (key, lst.pop())

    async def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    async def lrange(self, key: str, start: int, end: int) -> list[str]:
        lst = self.lists.get(key, [])
        if end == -1:
            return lst[start:]
        return lst[start : end + 1]

    async def zadd(self, key: str, mapping: dict[str, float]):
        zset = self.zsets.setdefault(key, {})
        zset.update(mapping)
        return len(mapping)

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    async def zrangebyscore(self, key: str, min: str | float, max: float):
        zset = self.zsets.get(key, {})
        low = float("-inf") if min == "-inf" else float(min)
        return [member for member, score in zset.items() if low <= score <= float(max)]

    async def zrem(self, key: str, member: str) -> int:
        zset = self.zsets.get(key, {})
        return 1 if zset.pop(member, None) is not None else 0

    async def aclose(self):
        return None


@pytest.fixture
def fake_redis():
    client = FakeAsyncRedis()
    set_redis_client(client)
    yield client
    set_redis_client(None)


@pytest.fixture
async def async_db_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def test_session(async_db_engine):
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(async_db_engine, fake_redis):
    session_factory = async_sessionmaker(
        bind=async_db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
