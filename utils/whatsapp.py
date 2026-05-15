import logging
import os
import re

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

WHATSAPP_TOKEN = (os.getenv("WHATSAPP_TOKEN") or "").strip()
WHATSAPP_PHONE_NUMBER_ID = (os.getenv("WHATSAPP_PHONE_NUMBER_ID") or "").strip()
WHATSAPP_API_VERSION = (os.getenv("WHATSAPP_API_VERSION") or "v19.0").strip()
WHATSAPP_TEMPLATE_NAME = (os.getenv("WHATSAPP_REENGAGEMENT_TEMPLATE_NAME") or "").strip()
WHATSAPP_TEMPLATE_LANGUAGE = (os.getenv("WHATSAPP_TEMPLATE_LANGUAGE") or "en_US").strip()
REQUEST_TIMEOUT_SECONDS = 15


def _normalize_phone_number(phone_number: str | None) -> str:
    phone_number = (phone_number or "").strip()
    return re.sub(r"[^\d]", "", phone_number)


def _is_configured() -> bool:
    return bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID)


def _post_whatsapp_payload(to: str, data: dict) -> bool:
    if not _is_configured():
        logger.warning(
            "Skipping WhatsApp message because WHATSAPP_TOKEN or "
            "WHATSAPP_PHONE_NUMBER_ID is not configured."
        )
        return False

    recipient = _normalize_phone_number(to)
    if not recipient:
        logger.warning("Skipping WhatsApp message because recipient phone number is empty.")
        return False

    data["to"] = recipient
    url = f"https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(
            url,
            headers=headers,
            json=data,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException:
        logger.exception("WhatsApp API request failed for recipient %s.", recipient)
        return False

    logger.info("WhatsApp message sent to %s.", recipient)
    return True


def send_whatsapp_message(to: str, text: str) -> bool:
    data = {
        "messaging_product": "whatsapp",
        "type": "text",
        "text": {"body": text},
    }
    return _post_whatsapp_payload(to, data)


def send_whatsapp_template_message(
    to: str,
    template_name: str = WHATSAPP_TEMPLATE_NAME,
    language_code: str = WHATSAPP_TEMPLATE_LANGUAGE,
) -> bool:
    if not template_name:
        logger.warning("Skipping WhatsApp template message because template name is not configured.")
        return False

    data = {
        "messaging_product": "whatsapp",
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
        },
    }
    return _post_whatsapp_payload(to, data)
