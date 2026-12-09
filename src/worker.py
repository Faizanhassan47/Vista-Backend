"""Entry point to start background workers."""

import asyncio
import logging

from src.config.database import connect
from src.services.job_queue import init_job_queue_schema
from src.workers.job_queue_worker import job_queue_loop


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("pathology.worker")


async def main():
    try:
        init_job_queue_schema(connect)
    except Exception:
        logger.exception("background_jobs schema init failed")
    stop_event = asyncio.Event()
    logger.info("Starting job queue worker")
    await job_queue_loop(connect, stop_event)


if __name__ == "__main__":
    asyncio.run(main())
