import json
import logging
from typing import Any
import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger("supportops.redis")

_redis_client: aioredis.Redis | None = None


def get_redis_client() -> aioredis.Redis:
    """Return a singleton async Redis client."""
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=3.0,
        )
    return _redis_client


def set_redis_client(client: Any | None) -> None:
    """Override the Redis client (primarily for tests)."""
    global _redis_client
    _redis_client = client


async def close_redis_client() -> None:
    """Close the async Redis connection pool on application shutdown."""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def cache_get_json(key: str) -> Any | None:
    """Fetch and deserialize a JSON value from Redis, degrading gracefully on connection error."""
    try:
        client = get_redis_client()
        raw = await client.get(key)
        return json.loads(raw) if raw is not None else None
    except Exception as exc:
        logger.debug(f"Redis cache_get_json skipped for {key}: {exc}")
        return None


async def cache_set_json(key: str, value: Any, ttl_seconds: int = 60) -> None:
    """Serialize and cache a JSON value in Redis with TTL."""
    try:
        client = get_redis_client()
        await client.set(key, json.dumps(value, default=str), ex=ttl_seconds)
    except Exception as exc:
        logger.debug(f"Redis cache_set_json skipped for {key}: {exc}")


async def cache_delete(key: str) -> None:
    """Invalidate a cached key in Redis."""
    try:
        client = get_redis_client()
        await client.delete(key)
    except Exception as exc:
        logger.debug(f"Redis cache_delete skipped for {key}: {exc}")
