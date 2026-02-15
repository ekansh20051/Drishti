"""Utility functions for NetraPay."""
import re
import time
from typing import Optional, Callable
from functools import wraps

try:
    from word2number import w2n
    HAS_W2N = True
except ImportError:
    HAS_W2N = False


def parse_upi_payload(qr_data: str) -> dict:
    """
    Parse UPI QR code payload and extract merchant information.
    
    Args:
        qr_data: Raw QR code string
        
    Returns:
        dict with keys: 'merchant_name', 'vpa', 'amount' (if present)
    """
    result = {
        'merchant_name': None,
        'vpa': None,
        'amount': None,
        'raw': qr_data
    }
    
    # Check for UPI format: upi://pay?pa=... or upi://pay?...
    if 'upi://' in qr_data.lower() or 'pay?pa=' in qr_data.lower():
        # Parse query string parameters
        if '?' in qr_data:
            base, params = qr_data.split('?', 1)
            param_dict = {}
            for pair in params.split('&'):
                if '=' in pair:
                    key, value = pair.split('=', 1)
                    param_dict[key.lower()] = value
            
            # Extract merchant name (pn= or name=)
            result['merchant_name'] = param_dict.get('pn') or param_dict.get('name')
            result['vpa'] = param_dict.get('pa') or param_dict.get('vpa')
            result['amount'] = param_dict.get('am')
        
        # If no merchant name found, try to extract from base URL
        if not result['merchant_name']:
            # Try to extract domain or identifier
            if '@' in qr_data:
                parts = qr_data.split('@')
                if len(parts) > 1:
                    result['vpa'] = parts[0]
                    result['merchant_name'] = parts[1].split('/')[0].split('?')[0]
    
    # Fallback: if it's a simple VPA format
    elif '@' in qr_data and '.' in qr_data:
        parts = qr_data.split('@')
        result['vpa'] = parts[0] if parts else None
        result['merchant_name'] = parts[1].split('/')[0] if len(parts) > 1 else None
    
    # If still no merchant name, use last 12 chars of raw data
    if not result['merchant_name']:
        result['merchant_name'] = qr_data[-12:] if len(qr_data) > 12 else qr_data
    
    return result


def words_to_number(text: str) -> Optional[int]:
    """
    Convert spoken number words or digits to integer.
    
    Args:
        text: Input text (e.g., "fifty", "one hundred", "50")
        
    Returns:
        Integer value or None if parsing fails
    """
    # First, try to extract digits directly
    digits_match = re.search(r'\d+', text)
    if digits_match:
        return int(digits_match.group())
    
    # Try word2number if available
    if HAS_W2N:
        try:
            # Clean text: remove common words like "rupees", "rs", etc.
            cleaned = re.sub(r'\b(rupees?|rs\.?|rupee)\b', '', text, flags=re.IGNORECASE).strip()
            if cleaned:
                return w2n.word_to_num(cleaned)
        except (ValueError, AttributeError):
            pass
    
    # Manual parsing for common numbers
    number_words = {
        'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
        'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
        'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
        'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
        'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
        'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
        'hundred': 100, 'thousand': 1000
    }
    
    text_lower = text.lower()
    words = re.findall(r'\b\w+\b', text_lower)
    
    # Simple parsing for numbers up to 999
    total = 0
    current = 0
    
    for word in words:
        if word in number_words:
            value = number_words[word]
            if value == 100:
                current *= 100
            elif value == 1000:
                total = (total + current) * 1000
                current = 0
            else:
                current += value
        elif word in ['and']:
            continue
    
    total += current
    return total if total > 0 else None


def throttle(min_interval: float):
    """
    Decorator to throttle function calls to at most once per min_interval seconds.
    
    Args:
        min_interval: Minimum seconds between calls
    """
    def decorator(func: Callable) -> Callable:
        last_called = [0.0]
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            now = time.time()
            if now - last_called[0] >= min_interval:
                last_called[0] = now
                return func(*args, **kwargs)
            return None
        
        return wrapper
    return decorator


def generate_beep(frequency: int = 100, duration_ms: int = 100, sample_rate: int = 44100):
    """
    Generate a beep waveform.
    
    Args:
        frequency: Frequency in Hz (80-150 for low beep)
        duration_ms: Duration in milliseconds
        sample_rate: Sample rate for audio
        
    Returns:
        numpy array of audio samples
    """
    import numpy as np
    
    duration = duration_ms / 1000.0
    t = np.linspace(0, duration, int(sample_rate * duration), False)
    wave = np.sin(2 * np.pi * frequency * t)
    
    # Apply envelope to avoid clicks
    envelope = np.exp(-t * 5)  # Exponential decay
    wave = wave * envelope
    
    # Convert to 16-bit PCM
    wave = (wave * 32767).astype(np.int16)
    return wave


def play_beep(frequency: int = 100, duration_ms: int = 100):
    """
    Play a beep sound (cross-platform).
    
    Args:
        frequency: Frequency in Hz
        duration_ms: Duration in milliseconds
    """
    try:
        import simpleaudio as sa
        import numpy as np
        
        wave = generate_beep(frequency, duration_ms)
        play_obj = sa.play_buffer(wave, 1, 2, 44100)
        play_obj.wait_done()
    except ImportError:
        # Fallback to system beep
        import sys
        if sys.platform == 'win32':
            import winsound
            winsound.Beep(frequency, duration_ms)
        else:
            # macOS/Linux: use system beep
            import os
            os.system(f'printf "\a"')  # ASCII bell

