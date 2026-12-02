import asyncio
import logging
import signal
import uuid

from app.core.database import AsyncSessionLocal
from app.core.redis_client import close_redis_client, get_redis_client
from app.workers.queue import (
    AI_QUEUE_KEY,
    TicketJob,
    promote_due_delayed_jobs,
    schedule_retry_or_dlq,
)
from app.workers.tasks import AIProcessorFn, process_ticket_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("supportops.worker")


async def run_worker_iteration(
    redis_client,
    session_factory=AsyncSessionLocal,
    ai_processor: AIProcessorFn | None = None,
    pop_timeout: int = 2,
) -> bool:
    """Promote due retries and process at most one job from the Redis queue.

    Returns True if a job was popped and handled, False if the queue was empty.
    """
    await promote_due_delayed_jobs(redis_client)

    popped = await redis_client.brpop(AI_QUEUE_KEY, timeout=pop_timeout)
    if not popped:
        return False

    _, raw_payload = popped
    job = TicketJob.model_validate_json(raw_payload)
    logger.info(f"Processing job {job.job_id} (attempt {job.attempt}/{job.max_retries}) for ticket {job.ticket_id}")

    try:
        await process_ticket_job(
            uuid.UUID(job.ticket_id),
            session_factory=session_factory,
            ai_processor=ai_processor,
        )
    except Exception as exc:
        logger.error(f"Job {job.job_id} failed: {exc}")
        await schedule_retry_or_dlq(redis_client, job, str(exc))

    return True


async def worker_loop() -> None:
    """Continuously consume AI jobs from Redis until SIGINT/SIGTERM."""
    running = True

    def _stop(*_args):
        nonlocal running
        logger.info("Shutdown signal received; stopping worker loop...")
        running = False

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _stop)
        except (ValueError, NotImplementedError):
            pass

    redis_client = get_redis_client()
    logger.info("SupportOps AI background worker started and listening on Redis")

    try:
        while running:
            try:
                await run_worker_iteration(redis_client)
            except Exception as exc:
                logger.error(f"Worker iteration error: {exc}")
                await asyncio.sleep(2)
    finally:
        await close_redis_client()
        logger.info("SupportOps AI background worker stopped cleanly")


if __name__ == "__main__":
    asyncio.run(worker_loop())
