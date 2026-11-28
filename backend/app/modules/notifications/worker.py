"""Run due plan reminders and queued push notifications on API & worker loops."""

import asyncio
import logging

from app.db.session import SessionLocal
from app.modules.notifications.service import dispatch_pending_pushes
from app.modules.plans.service import process_due_reminders

logger = logging.getLogger(__name__)


def run_notification_cycle() -> tuple[int, int]:
    with SessionLocal() as session:
        reminders = process_due_reminders(session)
        pushes = dispatch_pending_pushes(session)
        return reminders, pushes


async def notification_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_notification_cycle)
        except Exception:
            logger.error("Notification reminder cycle failed")
        await asyncio.sleep(60)
