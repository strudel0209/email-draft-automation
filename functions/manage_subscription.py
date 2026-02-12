"""
Azure Function: manage_subscription (Timer Trigger)

Runs every 2 days to create or renew the Microsoft Graph webhook
subscription that monitors the shared mailbox Inbox for new emails.
"""

import asyncio
import json
import logging

import azure.functions as func

from shared.graph_client import create_or_renew_subscription

bp = func.Blueprint()
logger = logging.getLogger(__name__)


@bp.timer_trigger(
    schedule="0 0 */2 * * *",        # every 2 days at midnight
    arg_name="timer",
    run_on_startup=True,              # ensure subscription exists on deploy
)
def manage_subscription(timer: func.TimerRequest) -> None:
    """Create or renew the Graph change-notification subscription."""
    if timer.past_due:
        logger.warning("Timer is past due – renewing subscription immediately.")

    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(create_or_renew_subscription())
        logger.info("Subscription result: %s", json.dumps(result))
    except Exception:
        logger.exception("Failed to create/renew Graph subscription.")
        raise
    finally:
        loop.close()
