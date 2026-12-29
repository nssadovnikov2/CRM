"""Notification delivery worker.

Claims due notifications with ``FOR UPDATE SKIP LOCKED``, marks them
``PROCESSING`` with a lease, commits, then calls the channel adapter outside
the transaction and records the outcome. Stale leases are recovered on every
batch.
"""

import asyncio
import logging
import os
import socket
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, settings
from app.core.db import SessionLocal
from app.integrations.notifications.base import (
    ChannelNotConfiguredError,
    NotificationAdapter,
)
from app.integrations.notifications.registry import build_adapters
from app.modules.notifications.enums import NotificationStatus
from app.modules.notifications.models import Notification

logger = logging.getLogger("app.worker")

SessionFactory = async_sessionmaker[AsyncSession]
Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _due_condition(now: datetime, max_attempts: int):
    pending_due = and_(
        Notification.status == NotificationStatus.PENDING.value,
        Notification.scheduled_for <= now,
        or_(Notification.next_attempt_at.is_(None), Notification.next_attempt_at <= now),
    )
    retry_due = and_(
        Notification.status == NotificationStatus.FAILED.value,
        Notification.next_attempt_at.is_not(None),
        Notification.next_attempt_at <= now,
        Notification.attempts < max_attempts,
    )
    return or_(pending_due, retry_due)


async def recover_expired_leases(
    session: AsyncSession, *, now: datetime, lease_seconds: int, max_attempts: int
) -> int:
    threshold = now - timedelta(seconds=lease_seconds)
    stale = and_(
        Notification.status == NotificationStatus.PROCESSING.value,
        Notification.locked_at.is_not(None),
        Notification.locked_at < threshold,
    )
    exhausted = await session.execute(
        update(Notification)
        .where(stale, Notification.attempts >= max_attempts)
        .values(
            status=NotificationStatus.FAILED.value,
            next_attempt_at=None,
            locked_at=None,
            locked_by=None,
            last_error="lease_expired",
        )
        .execution_options(synchronize_session=False)
    )
    requeued = await session.execute(
        update(Notification)
        .where(stale, Notification.attempts < max_attempts)
        .values(
            status=NotificationStatus.PENDING.value,
            next_attempt_at=now,
            locked_at=None,
            locked_by=None,
            last_error="lease_expired",
        )
        .execution_options(synchronize_session=False)
    )
    return int(getattr(exhausted, "rowcount", 0) or 0) + int(getattr(requeued, "rowcount", 0) or 0)


async def claim_batch(
    session: AsyncSession, *, worker_id: str, now: datetime, config: Settings
) -> list[uuid.UUID]:
    await recover_expired_leases(
        session,
        now=now,
        lease_seconds=config.notification_lease_seconds,
        max_attempts=config.notification_max_attempts,
    )
    ids = list(
        (
            await session.scalars(
                select(Notification.id)
                .where(_due_condition(now, config.notification_max_attempts))
                .order_by(
                    Notification.scheduled_for.asc(),
                    Notification.created_at.asc(),
                    Notification.id.asc(),
                )
                .with_for_update(skip_locked=True)
                .limit(config.notification_batch_size)
            )
        ).all()
    )
    if ids:
        await session.execute(
            update(Notification)
            .where(Notification.id.in_(ids))
            .values(
                status=NotificationStatus.PROCESSING.value,
                locked_at=now,
                locked_by=worker_id,
                attempts=Notification.attempts + 1,
                next_attempt_at=None,
            )
            .execution_options(synchronize_session=False)
        )
    await session.commit()
    return ids


async def _deliver_one(
    session_factory: SessionFactory,
    notification_id: uuid.UUID,
    *,
    worker_id: str,
    adapters: dict[str, NotificationAdapter],
    config: Settings,
    clock: Clock,
) -> bool:
    async with session_factory() as session:
        notification = await session.scalar(select(Notification).where(Notification.id == notification_id))
        if (
            notification is None
            or notification.status != NotificationStatus.PROCESSING.value
            or notification.locked_by != worker_id
        ):
            return False

    channel = notification.channel
    attempts = notification.attempts
    status: NotificationStatus
    error: str | None = None
    try:
        adapter = adapters.get(channel)
        if adapter is None:
            raise ChannelNotConfiguredError("channel_not_configured")
        await adapter.send(notification)
        status = NotificationStatus.SENT
    except ChannelNotConfiguredError:
        status = NotificationStatus.SKIPPED
        error = "channel_not_configured"
    except Exception as exc:
        status = NotificationStatus.FAILED
        error = f"{type(exc).__name__}: {exc}"[:1000]

    now = clock()
    values: dict[str, object] = {
        "status": status.value,
        "locked_at": None,
        "locked_by": None,
        "last_error": error,
    }
    if status == NotificationStatus.SENT:
        values["sent_at"] = now
        values["next_attempt_at"] = None
    elif status == NotificationStatus.SKIPPED:
        values["next_attempt_at"] = None
    elif attempts >= config.notification_max_attempts:
        values["next_attempt_at"] = None
    else:
        delay = config.notification_retry_base_seconds * (2 ** max(attempts - 1, 0))
        values["next_attempt_at"] = now + timedelta(seconds=delay)

    async with session_factory() as session:
        result = await session.execute(
            update(Notification)
            .where(
                Notification.id == notification_id,
                Notification.status == NotificationStatus.PROCESSING.value,
                Notification.locked_by == worker_id,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        return bool(getattr(result, "rowcount", 0))


async def run_once(
    *,
    session_factory: SessionFactory | None = None,
    worker_id: str | None = None,
    config: Settings | None = None,
    adapters: dict[str, NotificationAdapter] | None = None,
    now_fn: Clock | None = None,
) -> int:
    """Claim and process at most one batch of due notifications."""
    factory = session_factory or SessionLocal
    cfg = config or settings
    clock = now_fn or _now
    w_id = worker_id or default_worker_id()
    adapter_map = adapters if adapters is not None else build_adapters(cfg)

    async with factory() as session:
        ids = await claim_batch(session, worker_id=w_id, now=clock(), config=cfg)
    if not ids:
        return 0

    processed = 0
    for notification_id in ids:
        delivered = await _deliver_one(
            factory,
            notification_id,
            worker_id=w_id,
            adapters=adapter_map,
            config=cfg,
            clock=clock,
        )
        if delivered:
            processed += 1
    logger.info(
        "notification batch processed",
        extra={"worker_id": w_id, "claimed": len(ids), "processed": processed},
    )
    return processed


async def run_forever(
    *,
    stop_event: asyncio.Event | None = None,
    session_factory: SessionFactory | None = None,
    worker_id: str | None = None,
    config: Settings | None = None,
    adapters: dict[str, NotificationAdapter] | None = None,
) -> None:
    cfg = config or settings
    w_id = worker_id or default_worker_id()
    stop = stop_event or asyncio.Event()
    while not stop.is_set():
        try:
            processed = await run_once(
                session_factory=session_factory,
                worker_id=w_id,
                config=cfg,
                adapters=adapters,
            )
        except Exception:
            logger.exception("notification worker iteration failed", extra={"worker_id": w_id})
            processed = 0
        if processed == 0:
            try:
                await asyncio.wait_for(stop.wait(), timeout=cfg.notification_poll_interval_seconds)
            except TimeoutError:
                pass
