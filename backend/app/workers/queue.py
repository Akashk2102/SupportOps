import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field

from app.core.redis_client import get_redis_client

logger = logging.getLogger("supportops.queue")

AI_QUEUE_KEY = "supportops:ai_queue"
AI_DELAYED_ZSET_KEY = "supportops:ai_delayed"
AI_DLQ_KEY = "supportops:ai_dlq"


class TicketJob(BaseModel):
    job_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    ticket_id: str
    attempt: int = 1
    max_retries: int = 3
    enqueued_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_error: str | None = None


async def enqueue_ticket_processing(
    ticket_id: uuid.UUID,
    redis_client: Any | None = None,
) -> bool:
    """Push a ticket AI processing job onto the Redis queue.

    Returns True when queued in Redis, or False if Redis is unavailable.
    """
    client = redis_client or get_redis_client()
    job = TicketJob(ticket_id=str(ticket_id))
    try:
        await client.lpush(AI_QUEUE_KEY, job.model_dump_json())
        logger.info(f"Enqueued AI job {job.job_id} for ticket {ticket_id}")
        return True
    except Exception as exc:
        logger.warning(f"Redis unavailable; could not enqueue ticket {ticket_id}: {exc}")
        return False


async def schedule_retry_or_dlq(
    redis_client: Any,
    job: TicketJob,
    error_message: str,
    base_delay_seconds: int = 2,
) -> str:
    """Retry a failed job with exponential backoff or move it to the Dead Letter Queue."""
    job.last_error = error_message[:500]
    if job.attempt < job.max_retries:
        delay = base_delay_seconds * (2 ** (job.attempt - 1))
        job.attempt += 1
        run_at = time.time() + delay
        await redis_client.zadd(AI_DELAYED_ZSET_KEY, {job.model_dump_json(): run_at})
        logger.warning(
            f"Scheduled retry #{job.attempt} for ticket {job.ticket_id} in {delay}s"
        )
        return "RETRIED"

    await redis_client.lpush(AI_DLQ_KEY, job.model_dump_json())
    logger.error(
        f"Job {job.job_id} for ticket {job.ticket_id} exhausted {job.max_retries} attempts; moved to DLQ"
    )
    return "DLQ"


async def promote_due_delayed_jobs(redis_client: Any, now_ts: float | None = None) -> int:
    """Move delayed retry jobs whose scheduled time has passed back onto the active queue."""
    cutoff = now_ts if now_ts is not None else time.time()
    due_items = await redis_client.zrangebyscore(AI_DELAYED_ZSET_KEY, min="-inf", max=cutoff)
    if not due_items:
        return 0

    promoted = 0
    for raw_job in due_items:
        removed = await redis_client.zrem(AI_DELAYED_ZSET_KEY, raw_job)
        if removed:
            await redis_client.lpush(AI_QUEUE_KEY, raw_job)
            promoted += 1
    return promoted


async def get_queue_stats(redis_client: Any | None = None) -> dict[str, Any]:
    """Return current Redis queue lengths and recent Dead Letter Queue entries."""
    client = redis_client or get_redis_client()
    try:
        queued = await client.llen(AI_QUEUE_KEY)
        delayed = await client.zcard(AI_DELAYED_ZSET_KEY)
        dlq_count = await client.llen(AI_DLQ_KEY)
        dlq_preview_raw = await client.lrange(AI_DLQ_KEY, 0, 9)
        dlq_preview = [TicketJob.model_validate_json(item).model_dump() for item in dlq_preview_raw]
        return {
            "redis_connected": True,
            "queued": queued,
            "delayed_retries": delayed,
            "dlq_count": dlq_count,
            "dlq_recent": dlq_preview,
        }
    except Exception as exc:
        logger.debug(f"Could not read Redis queue stats: {exc}")
        return {
            "redis_connected": False,
            "queued": 0,
            "delayed_retries": 0,
            "dlq_count": 0,
            "dlq_recent": [],
        }
