"""Payment processing: confirmation and amount input."""
import logging
import speech_recognition as sr
import time
from typing import Optional

from .utils import words_to_number, parse_upi_payload

logger = logging.getLogger(__name__)

# Lazy import tkinter - only import when needed
TKINTER_AVAILABLE = False
tk = None

def _check_tkinter():
    """Check if tkinter is available and import it if so."""
    global TKINTER_AVAILABLE, tk
    if tk is not None:
        return TKINTER_AVAILABLE
    
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, '-c', 'import tkinter as tk; w = tk.Tk(); w.destroy()'],
            capture_output=True,
            timeout=2
        )
        if result.returncode == 0:
            import tkinter as tk_module
            tk = tk_module
            TKINTER_AVAILABLE = True
            return True
    except Exception as e:
        logger.debug(f"Tkinter check failed: {e}")
    
    TKINTER_AVAILABLE = False
    return False


class PaymentProcessor:
    """Handles payment confirmation and amount processing."""
    
    def __init__(self, tts, microphone=None, scanner=None):
        """
        Initialize payment processor.
        
        Args:
            tts: TTS instance
            microphone: Microphone source (optional)
            scanner: QRScanner instance for capturing receipt snapshot (optional)
        """
        self.tts = tts
        self.recognizer = sr.Recognizer()
        self.microphone = microphone
        self.scanner = scanner
        if not self.microphone:
            try:
                self.microphone = sr.Microphone()
            except Exception as e:
                logger.warning(f"Could not initialize microphone: {e}")
    
    def confirm_merchant(self, qr_data: str) -> bool:
        """
        Confirm merchant from QR data.
        
        Args:
            qr_data: QR code payload
            
        Returns:
            True if confirmed, False if cancelled
        """
        # Parse QR payload
        qr_info = parse_upi_payload(qr_data)
        merchant_name = qr_info.get('merchant_name', 'Unknown Merchant')
        
        # Clean merchant name (remove URL encoding)
        import urllib.parse
        try:
            merchant_name = urllib.parse.unquote(merchant_name)
        except:
            pass
        
        # Replace underscores and special chars with spaces
        merchant_name = merchant_name.replace('_', ' ').replace('%20', ' ')
        
        logger.info(f"Detected merchant: {merchant_name}")
        
        # Announce merchant clearly with more detail
        import time
        self.tts.speak(f"QR code scanned successfully. Merchant detected: {merchant_name}.")
        time.sleep(1.5)  # Wait for first message to finish
        self.tts.speak(f"Do you want to proceed with payment to {merchant_name}? Say yes to continue, or no to cancel.")
        
        # Listen for confirmation (with retries)
        if not self.microphone:
            logger.error("Microphone not available for confirmation")
            return False
        
        # Try up to 3 times to get confirmation
        for attempt in range(3):
            try:
                logger.info(f"Listening for confirmation (attempt {attempt + 1}/3)...")
                with self.microphone as source:
                    # Adjust for ambient noise
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.3)
                    audio = self.recognizer.listen(source, timeout=8, phrase_time_limit=5)
                
                try:
                    text = self.recognizer.recognize_google(audio).lower()
                    logger.info(f"Confirmation response: '{text}'")
                    
                    # Check for positive responses (expanded list)
                    positive_words = [
                        'yes', 'yeah', 'yup', 'proceed', 'confirm', 'confirmed', 
                        'go ahead', 'ok', 'okay', 'continue', 'sure', 'correct',
                        'right', 'affirmative', 'accept'
                    ]
                    negative_words = [
                        'no', 'nope', 'cancel', 'cancelled', 'stop', 'abort', 
                        'wrong', 'incorrect', 'reject', 'decline'
                    ]
                    
                    # Check for positive
                    if any(word in text for word in positive_words):
                        logger.info("✅ Confirmation received")
                        self.tts.speak(f"Payment confirmed for {merchant_name}.")
                        import time
                        time.sleep(2.0)  # Wait for message to finish
                        self.tts.speak("Now, please tell me the amount you want to pay.")
                        return True
                    
                    # Check for negative
                    elif any(word in text for word in negative_words):
                        logger.info("❌ Cancellation received")
                        time.sleep(0.3)
                        self.tts.speak("Payment cancelled. Thank you.")
                        return False
                    else:
                        # Unclear response
                        logger.warning(f"Unclear response: '{text}'")
                        if attempt < 2:
                            self.tts.speak("I didn't understand. Please say confirm or cancel.")
                        else:
                            self.tts.speak("Cancelled due to unclear response.")
                            return False
                
                except sr.UnknownValueError:
                    logger.warning(f"Could not understand audio (attempt {attempt + 1}/3)")
                    if attempt < 2:
                        self.tts.speak("I didn't hear that clearly. Please say confirm or cancel.")
                    else:
                        self.tts.speak("Could not understand. Cancelling.")
                        return False
                        
                except sr.RequestError as e:
                    logger.error(f"Speech recognition error: {e}")
                    if attempt < 2:
                        self.tts.speak("Speech recognition error. Please try again.")
                    else:
                        self.tts.speak("Speech recognition failed. Cancelling.")
                        return False
            
            except sr.WaitTimeoutError:
                logger.warning(f"Confirmation timeout (attempt {attempt + 1}/3)")
                if attempt < 2:
                    self.tts.speak("I didn't hear anything. Please say confirm or cancel.")
                else:
                    self.tts.speak("No response received. Cancelling.")
                    return False
        
        # If we get here, all attempts failed
        logger.warning("All confirmation attempts failed")
        self.tts.speak("Cancelled.")
        return False
    
    def get_amount(self) -> Optional[int]:
        """
        Get payment amount from user voice input.
        
        Returns:
            Amount in rupees or None if failed
        """
        self.tts.speak("Please say the amount.")
        
        if not self.microphone:
            logger.error("Microphone not available for amount input")
            return None
        
        # Try twice to understand the amount
        for attempt in range(2):
            try:
                with self.microphone as source:
                    audio = self.recognizer.listen(source, timeout=6, phrase_time_limit=5)
                
                try:
                    text = self.recognizer.recognize_google(audio)
                    logger.info(f"Amount response: {text}")
                    
                    # Parse amount (handles phrases like 'pay 2000')
                    amount = words_to_number(text)
                    if amount and amount > 0:
                        logger.info(f"Parsed amount: {amount}")
                        # Directly use the parsed amount without extra voice confirmation
                        return amount
                    else:
                        if attempt == 0:
                            self.tts.speak("I didn't understand the amount. Please say the amount in rupees.")
                        continue
                
                except sr.UnknownValueError:
                    if attempt == 0:
                        self.tts.speak("I didn't understand the amount. Please say again.")
                    continue
                except sr.RequestError as e:
                    logger.error(f"Speech recognition error: {e}")
                    return None
            
            except sr.WaitTimeoutError:
                if attempt == 0:
                    self.tts.speak("I didn't understand the amount. Please say again.")
                continue
        
        # Failed after retries
        return None
    
    def show_success_screen(self, amount: int, merchant_name: str, duration: int = 6):
        """
        Show success screen with transaction details.
        
        Args:
            amount: Amount in rupees
            merchant_name: Merchant name
            duration: Display duration in seconds
        """
        # Check if tkinter is available
        if not _check_tkinter():
            # Console fallback
            print("\n" + "="*60)
            print("✅ TRANSACTION SUCCESSFUL")
            print("="*60)
            print(f"\n₹{amount}")
            print(f"sent to")
            print(f"{merchant_name}\n")
            print("="*60)
            print(f"\n(Press Enter to continue...)")
            try:
                input()
            except:
                import time
                time.sleep(2)
            return
        
        # Use tkinter if available
        try:
            window = tk.Tk()
            window.title("Transaction Successful")
            window.configure(bg='green')
            
            # Remove window decorations and make fullscreen via geometry
            window.overrideredirect(True)  # Remove title bar
            
            # Get screen dimensions and set window to full screen
            screen_width = window.winfo_screenwidth()
            screen_height = window.winfo_screenheight()
            window.geometry(f"{screen_width}x{screen_height}+0+0")
            
            # Make it on top (with error handling)
            try:
                window.attributes('-topmost', True)
            except Exception as e:
                logger.warning(f"Could not set topmost: {e}")
            
            # Lift window to front
            window.lift()
            window.focus_force()
            
            # Create label with transaction details
            message = f"Transaction Successful\n\n₹{amount}\n\nsent to\n\n{merchant_name}"
            label = tk.Label(
                window,
                text=message,
                font=('Arial', 48, 'bold'),
                bg='green',
                fg='white',
                justify='center'
            )
            label.pack(expand=True)
            
            # Auto-dismiss
            window.after(duration * 1000, window.destroy)
            
            # Also allow manual dismiss
            def on_key(event):
                window.destroy()
            window.bind('<Key>', on_key)
            window.bind('<Button-1>', lambda e: window.destroy())
            
            window.mainloop()
        except Exception as e:
            logger.error(f"Failed to show success screen: {e}")
            # Fallback to console
            print(f"\n✅ Transaction Successful: ₹{amount} sent to {merchant_name}")
    
    def process_transaction(self, qr_data: str) -> Optional[dict]:
        """
        Process complete transaction flow.
        
        Args:
            qr_data: QR code payload
            
        Returns:
            Transaction dict with 'amount', 'merchant_name', 'status' or None if cancelled
        """
        # Parse merchant info
        qr_info = parse_upi_payload(qr_data)
        merchant_name = qr_info.get('merchant_name', 'Unknown Merchant')
        
        # Confirm merchant
        if not self.confirm_merchant(qr_data):
            return None
        
        # Get amount
        amount = self.get_amount()
        if not amount:
            logger.warning("Failed to get amount")
            self.tts.speak("Unable to process amount. Payment cancelled.")
            return None
        
        # Create transaction record
        transaction = {
            'amount': amount,
            'merchant_name': merchant_name,
            'vpa': qr_info.get('vpa'),
            'status': 'success',
            'qr_data': qr_data
        }
        
        # Print exact success log (do not change format)
        print(f"Transaction Successful: ₹{amount} sent to {merchant_name}")
        # Additional terminal output including raw QR data for reference
        print(f"QR Data: {qr_data}")
        
        # Show success screen
        self.show_success_screen(amount, merchant_name)
        
        # Additional success voice prompt
        import time
        self.tts.speak("Transaction completed successfully!")
        time.sleep(1.5)
        
        # Capture receipt snapshot after payment success
        receipt_path = None
        if self.scanner:
            receipt_path = self.scanner.capture_receipt_snapshot()
        transaction['receipt_path'] = receipt_path
        
        return transaction

