"""
NOTIFICATION MODULE - Send QR snapshot and transaction details to phone number.

This file contains the code to automatically send QR snapshots and transaction messages
to a configured phone number (default: 9136111635) via WhatsApp or SMS.

Location: netrapay/notify.py
Function: send_qr_snapshot() - Called automatically after successful payment

The snapshot is automatically taken when QR is detected (in camera.py),
and the message is automatically sent after payment confirmation (in main.py).
"""
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

# Default number to notify (India). Override with env NOTIFY_PHONE.
DEFAULT_NOTIFY_PHONE = "9136111635"


def _normalize_phone(phone: str) -> str:
    """Ensure phone has country code for India (+91) and E.164 format for APIs."""
    s = phone.strip().replace(" ", "").replace("-", "")
    if not s.startswith("+"):
        if s.startswith("91") and len(s) == 12:
            return "+" + s
        if len(s) == 10:
            return "+91" + s
        return "+91" + s.lstrip("0")
    return s


def send_qr_snapshot(
    snapshot_path: Optional[str],
    amount: float,
    merchant_name: str,
    phone: Optional[str] = None,
) -> bool:
    """
    AUTOMATICALLY send QR snapshot and transaction details to configured phone number.
    
    This function is called automatically after successful payment confirmation.
    It sends:
    - QR snapshot image (if available)
    - Transaction details message (amount, merchant, status)
    
    Tries, in order:
    1. WhatsApp via pywhatkit (sends image + message). Requires WhatsApp Web logged in.
    2. SMS via Twilio (text only) if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN are set.

    Args:
        snapshot_path: Path to the QR snapshot image file (automatically saved when QR detected), or None.
        amount: Transaction amount (e.g. 100.0).
        merchant_name: Merchant name for the message.
        phone: Recipient phone (default: env NOTIFY_PHONE or 9136111635).

    Returns:
        True if at least one channel succeeded, False otherwise.
    """
    to_number = _normalize_phone(phone or os.environ.get("NOTIFY_PHONE", DEFAULT_NOTIFY_PHONE))
    # Enhanced message with transaction details
    message_text = (
        f"✅ Transaction Successful!\n\n"
        f"Amount: ₹{amount:.2f}\n"
        f"Merchant: {merchant_name}\n"
        f"Status: Payment Confirmed\n\n"
        f"QR snapshot attached above."
    )
    
    logger.info(f"📤 Automatically sending notification to {to_number}")
    logger.info(f"   Amount: ₹{amount:.2f}, Merchant: {merchant_name}")

    sent = False

    # 1. WhatsApp via pywhatkit (image + message). Requires WhatsApp Web logged in.
    try:
        import pywhatkit as pwk
    except ImportError:
        logger.debug("pywhatkit not installed; skipping WhatsApp")
    else:
        try:
            if snapshot_path and os.path.isfile(snapshot_path):
                # Send image (opens WhatsApp Web, pastes file path and sends)
                # Automatically send QR snapshot image
                logger.info(f"   Sending QR snapshot image via WhatsApp...")
                pwk.sendimg_or_video_immediately(to_number, snapshot_path, wait_time=15, tab_close=False, close_time=3)
                # Automatically send transaction details message
                logger.info(f"   Sending transaction details message via WhatsApp...")
                pwk.sendwhatmsg_instantly(to_number, message_text, wait_time=2, tab_close=True, close_time=3)
                logger.info(f"✅ WhatsApp notification sent successfully to {to_number}")
                sent = True
            else:
                pwk.sendwhatmsg_instantly(to_number, message_text, wait_time=15, tab_close=True, close_time=3)
                logger.info(f"WhatsApp message sent to {to_number}")
                sent = True
        except Exception as e:
            logger.warning(f"WhatsApp send failed: {e}")

    # 2. SMS via Twilio (text only)
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_PHONE_NUMBER")
    if account_sid and auth_token and from_number and not sent:
        try:
            from twilio.rest import Client
            client = Client(account_sid, auth_token)
            body = f"NetraPay: {message_text}"
            if snapshot_path and os.path.isfile(snapshot_path):
                body += " (QR snapshot saved locally)"
            logger.info(f"   Sending SMS via Twilio...")
            client.messages.create(to=to_number, from_=from_number, body=body)
            logger.info(f"✅ SMS notification sent successfully to {to_number}")
            sent = True
        except ImportError:
            logger.debug("twilio not installed; skipping SMS")
        except Exception as e:
            logger.warning(f"Twilio SMS failed: {e}")

    if not sent:
        logger.warning("No notification sent (WhatsApp and SMS failed or not configured)")
    elif snapshot_path and os.path.isfile(snapshot_path):
        try:
            os.remove(snapshot_path)
        except OSError:
            pass

    return sent
