"""Send receipt snapshot and transaction details to phone number via Twilio SMS/MMS."""
import logging
import os
import time
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)

# Default target phone number
DEFAULT_TARGET_PHONE = "+919136111635"


def _normalize_phone(phone: str) -> str:
    """Ensure phone has country code and E.164 format."""
    s = phone.strip().replace(" ", "").replace("-", "")
    if not s.startswith("+"):
        if s.startswith("91") and len(s) == 12:
            return "+" + s
        if len(s) == 10:
            return "+91" + s
        return "+91" + s.lstrip("0")
    return s


def send_receipt_notification(
    snapshot_path: Optional[str],
    amount: float,
    merchant_name: str,
) -> bool:
    """
    Send receipt snapshot and transaction details to configured phone number via Twilio.
    
    Args:
        snapshot_path: Path to receipt snapshot image file, or None.
        amount: Transaction amount (e.g. 100.0).
        merchant_name: Merchant name for the message.
    
    Returns:
        True if message sent successfully, False otherwise.
    """
    # Get configuration from environment
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_FROM_NUMBER")
    target_phone = _normalize_phone(os.environ.get("TARGET_PHONE", DEFAULT_TARGET_PHONE))
    ngrok_base_url = os.environ.get("NGROK_BASE_URL")
    
    # Check if Twilio is configured
    if not account_sid or not auth_token or not from_number:
        error_msg = (
            "\n" + "="*70 + "\n"
            "⚠️  TWILIO SMS NOT CONFIGURED\n"
            "="*70 + "\n"
            "To enable SMS notifications to 9136111635, please set:\n\n"
            "  export TWILIO_ACCOUNT_SID='your_account_sid'\n"
            "  export TWILIO_AUTH_TOKEN='your_auth_token'\n"
            "  export TWILIO_FROM_NUMBER='+1234567890'  # Your Twilio phone number\n"
            "  export TARGET_PHONE='+919136111635'  # Optional, this is the default\n\n"
            "Get your Twilio credentials from: https://console.twilio.com/\n"
            "="*70 + "\n"
        )
        logger.warning(error_msg)
        print(error_msg)
        raise RuntimeError("Twilio configuration missing - SMS cannot be sent")
    
    # Format timestamp
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Create message text
    message_text = (
        f"Drishti Payment Receipt\n"
        f"Merchant: {merchant_name}\n"
        f"Amount: ₹{amount:.2f}\n"
        f"Time: {timestamp}"
    )
    
    try:
        from twilio.rest import Client
        client = Client(account_sid, auth_token)
        
        # Try to send MMS with image if snapshot available and ngrok URL provided
        if snapshot_path and os.path.isfile(snapshot_path) and ngrok_base_url:
            try:
                # Construct public URL for the image
                filename = os.path.basename(snapshot_path)
                image_url = f"{ngrok_base_url.rstrip('/')}/{filename}"
                
                logger.info(f"Sending MMS with image to {target_phone}")
                logger.info(f"Image URL: {image_url}")
                
                message = client.messages.create(
                    to=target_phone,
                    from_=from_number,
                    body=message_text,
                    media_url=[image_url]
                )
                logger.info(f"✅ MMS sent successfully. SID: {message.sid}")
                return True
            except Exception as e:
                logger.warning(f"MMS send failed: {e}. Falling back to SMS.")
        
        # Send SMS (with or without image URL)
        if snapshot_path and os.path.isfile(snapshot_path) and not ngrok_base_url:
            logger.info("MMS skipped — snapshot saved locally at " + snapshot_path)
            message_text += f"\n\nSnapshot saved locally at: {snapshot_path}"
        
        logger.info(f"Sending SMS to {target_phone} from {from_number}")
        logger.info(f"Message: {message_text[:100]}...")
        message = client.messages.create(
            to=target_phone,
            from_=from_number,
            body=message_text
        )
        logger.info(f"✅ SMS sent successfully. SID: {message.sid}")
        print(f"\n✅ SMS sent successfully to {target_phone}\n")
        return True
        
    except ImportError:
        error_msg = (
            "twilio package is not installed. Please install it:\n"
            "  pip install twilio\n\n"
            "Then set the required environment variables (see above)."
        )
        logger.error(error_msg)
        print(f"\n❌ {error_msg}\n")
        raise RuntimeError("twilio package not installed")
    except Exception as e:
        logger.error(f"Twilio send failed: {e}")
        raise
