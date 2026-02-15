"""Wake word listener running in background thread."""
import threading
import queue
import logging
import speech_recognition as sr

logger = logging.getLogger(__name__)


class WakeWordListener:
    """Listens for wake words in a background thread."""
    
    TRIGGER_WORDS = ["drishti", "make payment"]
    
    def __init__(self, event_queue: queue.Queue):
        """
        Initialize wake word listener.
        
        Args:
            event_queue: Queue to push events when wake word is detected
        """
        self.event_queue = event_queue
        self.recognizer = sr.Recognizer()
        self.microphone = None
        self.running = False
        self.listener_thread = None
        self._init_microphone()
    
    def _init_microphone(self):
        """Initialize microphone."""
        try:
            self.microphone = sr.Microphone()
            # Adjust for ambient noise
            with self.microphone as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
            logger.info("Microphone initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize microphone: {e}")
            self.microphone = None
    
    def _listen_loop(self):
        """Main listening loop running in background thread."""
        if not self.microphone:
            logger.error("Microphone not available, cannot start listener")
            return
        
        logger.info("Wake word listener started")
        
        while self.running:
            try:
                with self.microphone as source:
                    # Listen with short timeout to avoid blocking
                    audio = self.recognizer.listen(source, timeout=1, phrase_time_limit=3)
                
                try:
                    # Use Google recognizer (default)
                    text = self.recognizer.recognize_google(audio).lower()
                    logger.debug(f"Heard: {text}")
                    
                    # Check for trigger words
                    for trigger in self.TRIGGER_WORDS:
                        if trigger in text:
                            logger.info(f"Wake word detected: '{trigger}'")
                            self.event_queue.put("WAKE_WORD_DETECTED")
                            break
                
                except sr.UnknownValueError:
                    # No speech detected, continue
                    pass
                except sr.RequestError as e:
                    logger.warning(f"Speech recognition error: {e}")
                    # Continue listening even if API fails
                    continue
            
            except sr.WaitTimeoutError:
                # Timeout is expected, continue listening
                continue
            except Exception as e:
                logger.error(f"Listener error: {e}")
                if self.running:
                    import time
                    time.sleep(0.5)  # Brief pause before retrying
    
    def start(self):
        """Start the listener thread."""
        if not self.microphone:
            raise RuntimeError("Microphone not available")
        
        if not self.running:
            self.running = True
            self.listener_thread = threading.Thread(target=self._listen_loop, daemon=True)
            self.listener_thread.start()
            logger.info("Wake word listener thread started")
    
    def stop(self):
        """Stop the listener thread."""
        if self.running:
            self.running = False
            if self.listener_thread:
                self.listener_thread.join(timeout=2.0)
            logger.info("Wake word listener stopped")

