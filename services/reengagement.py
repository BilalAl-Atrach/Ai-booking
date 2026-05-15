import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

import models
from utils.whatsapp import WHATSAPP_TEMPLATE_NAME, send_whatsapp_message, send_whatsapp_template_message

logger = logging.getLogger(__name__)


def get_inactive_users(db: Session, days: int = 30):
    cutoff = datetime.utcnow() - timedelta(days=days)
    return (
        db.query(models.User)
        .filter(
            models.User.phone_number.isnot(None),
            (models.User.last_booking.is_(None)) | (models.User.last_booking < cutoff),
        )
        .all()
    )


def reengage_users(db: Session, days: int = 30) -> dict[str, int]:
    inactive_users = get_inactive_users(db, days=days)
    result = {"total": len(inactive_users), "sent": 0, "failed": 0}

    for user in inactive_users:
        name = user.name or "there"
        message = (
            f"Hi {name}, you haven't booked in a while. "
            "We have appointment slots available again. Reply here to book your next visit."
        )

        was_sent = (
            send_whatsapp_template_message(user.phone_number)
            if WHATSAPP_TEMPLATE_NAME
            else send_whatsapp_message(user.phone_number, message)
        )

        if was_sent:
            result["sent"] += 1
        else:
            result["failed"] += 1

    logger.info(
        "WhatsApp re-engagement completed: %s total, %s sent, %s failed.",
        result["total"],
        result["sent"],
        result["failed"],
    )
    return result
