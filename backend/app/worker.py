"""Notification worker process entry point (``python -m app.worker``)."""

import asyncio
import logging
import signal

from app.core.config import settings
from app.core.db import engine
from app.core.logging import configure_logging
from app.modules.notifications.worker import run_forever

logger = logging.getLogger("app.worker")


async def _main() -> None:
    configure_logging(settings.log_level)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    logger.info(
        "notification worker started",
        extra={
            "poll_interval": settings.notification_poll_interval_seconds,
            "lease_seconds": settings.notification_lease_seconds,
            "max_attempts": settings.notification_max_attempts,
        },
    )
    try:
        await run_forever(stop_event=stop)
    finally:
        await engine.dispose()
        logger.info("notification worker stopped")


def main() -> None:
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
