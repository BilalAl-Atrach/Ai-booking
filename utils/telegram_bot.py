import asyncio
import logging
import os
import re
import threading
from datetime import datetime, timedelta

import dateparser
from dotenv import load_dotenv
from telegram import Bot
from telegram.error import TelegramError

import models
from database import SessionLocal

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _clean_token(token: str | None) -> str:
    """Normalize common .env formatting mistakes without changing the token value."""
    token = (token or "").strip().strip('"').strip("'")
    return re.sub(r"\s+", "", token)


def _get_admin_chat_id() -> int | None:
    raw_chat_id = (os.getenv("ADMIN_CHAT_ID") or "").strip()
    if not raw_chat_id:
        return None

    try:
        return int(raw_chat_id)
    except ValueError:
        logger.error("ADMIN_CHAT_ID must be a numeric Telegram chat id.")
        return None


TELEGRAM_TOKEN = _clean_token(os.getenv("TELEGRAM_TOKEN"))
ADMIN_CHAT_ID = _get_admin_chat_id()
SLOT_DURATION_MINUTES = int(os.getenv("SLOT_DURATION_MINUTES", "60"))

if not TELEGRAM_TOKEN or ADMIN_CHAT_ID is None:
    logger.warning("TELEGRAM_TOKEN or ADMIN_CHAT_ID is not configured in .env.")

bot: Bot | None = None
listener_thread: threading.Thread | None = None
listener_started = False


def get_bot() -> Bot:
    global bot
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN is not configured.")

    if bot is None:
        bot = Bot(token=TELEGRAM_TOKEN)
    return bot


def notify_admin(message: str) -> bool:
    """Send notification to admin via Telegram."""
    if not TELEGRAM_TOKEN or ADMIN_CHAT_ID is None:
        logger.warning("Skipping Telegram notification because bot config is incomplete.")
        return False

    try:
        asyncio.run(_send_message(message))
        return True
    except Exception:
        logger.exception("Error sending Telegram message.")
        return False


async def _send_message(message: str) -> None:
    """Send message to admin asynchronously."""
    try:
        telegram_bot = get_bot()
        await telegram_bot.send_message(chat_id=ADMIN_CHAT_ID, text=message, parse_mode="HTML")
        logger.info("Message sent to admin.")
    except TelegramError:
        logger.exception("Telegram API error.")
        raise


def _strip_slot_command(text: str) -> str:
    text = text.strip()
    return re.sub(r"^/(slot|addslot|add_slot)(@\w+)?\s*", "", text, flags=re.IGNORECASE).strip()


def _contains_time(text: str) -> bool:
    return bool(
        re.search(r"\b\d{1,2}:\d{2}\b", text)
        or re.search(r"\b\d{1,2}\s*(am|pm)\b", text, flags=re.IGNORECASE)
    )


def parse_slot_datetime(text: str) -> datetime | None:
    """Parse a Telegram admin message into a slot start datetime."""
    cleaned_text = _strip_slot_command(text)
    if not cleaned_text or not _contains_time(cleaned_text):
        return None

    parsed = dateparser.parse(
        cleaned_text,
        settings={
            "PREFER_DATES_FROM": "future",
            "RETURN_AS_TIMEZONE_AWARE": False,
            "RELATIVE_BASE": datetime.now(),
        },
    )
    if parsed is None:
        return None

    return parsed.replace(second=0, microsecond=0)


def create_available_slot_from_text(text: str) -> tuple[bool, str]:
    start_dt = parse_slot_datetime(text)
    if start_dt is None:
        return (
            False,
            "I could not understand that date/time. Send something like:\n"
            "/slot 2026-05-20 14:00\n"
            "/slot tomorrow 3pm",
        )

    if start_dt <= datetime.now():
        return False, "That time is in the past. Please send a future date and time."

    end_dt = start_dt + timedelta(minutes=SLOT_DURATION_MINUTES)
    db = SessionLocal()
    try:
        existing_slot = db.query(models.Availability).filter(
            models.Availability.start_time == start_dt
        ).first()

        if existing_slot:
            status = "booked" if existing_slot.is_booked else "already available"
            return False, f"Slot {start_dt:%Y-%m-%d %H:%M} exists already and is {status}."

        new_slot = models.Availability(
            start_time=start_dt,
            end_time=end_dt,
            is_booked=False,
        )
        db.add(new_slot)
        db.commit()
        db.refresh(new_slot)

        return True, (
            f"Available slot added.\n"
            f"ID: {new_slot.id}\n"
            f"Start: {start_dt:%Y-%m-%d %H:%M}\n"
            f"End: {end_dt:%Y-%m-%d %H:%M}"
        )
    except Exception:
        db.rollback()
        logger.exception("Failed to create Telegram slot.")
        return False, "Something went wrong while creating the slot."
    finally:
        db.close()


async def _handle_admin_message(chat_id: int, text: str) -> None:
    if text.strip().lower() in {"/start", "/help"}:
        await _send_message(
            "Send a date/time to add an available slot.\n"
            "Examples:\n"
            "/slot 2026-05-20 14:00\n"
            "/slot tomorrow 3pm"
        )
        return

    _, reply = create_available_slot_from_text(text)
    telegram_bot = get_bot()
    await telegram_bot.send_message(chat_id=chat_id, text=reply)


async def _poll_admin_messages() -> None:
    offset = None
    telegram_bot = get_bot()
    logger.info("Telegram slot listener started.")

    while True:
        try:
            updates = await telegram_bot.get_updates(
                offset=offset,
                timeout=30,
                allowed_updates=["message"],
            )

            for update in updates:
                offset = update.update_id + 1
                message = update.message
                if not message or not message.text:
                    continue
                if ADMIN_CHAT_ID is None or message.chat_id != ADMIN_CHAT_ID:
                    logger.info("Ignoring Telegram message from unauthorized chat %s.", message.chat_id)
                    continue

                await _handle_admin_message(message.chat_id, message.text)
        except TelegramError:
            logger.exception("Telegram listener API error.")
            await asyncio.sleep(5)
        except Exception:
            logger.exception("Telegram listener failed.")
            await asyncio.sleep(5)


def start_slot_listener() -> bool:
    """Start a background Telegram polling listener for admin slot creation."""
    global listener_thread, listener_started

    if listener_started:
        return True

    if not TELEGRAM_TOKEN or ADMIN_CHAT_ID is None:
        logger.warning("Telegram slot listener is disabled because bot config is incomplete.")
        return False

    listener_started = True
    listener_thread = threading.Thread(
        target=lambda: asyncio.run(_poll_admin_messages()),
        name="telegram-slot-listener",
        daemon=True,
    )
    listener_thread.start()
    return True


async def main() -> None:
    await _send_message("Hello Admin, test message!")


if __name__ == "__main__":
    asyncio.run(main())
