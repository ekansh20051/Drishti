"""Text-to-Speech wrapper using pyttsx3."""
import threading
import queue
import logging

logger = logging.getLogger(__name__)


class TTS:
    """Thread-safe TTS wrapper that doesn't block."""
    
    def __init__(self):
        self.engine = None
        self.speech_queue = queue.Queue()
        self.worker_thread = None
        self.running = False
        self._init_engine()
    
    def _init_engine(self):
        """Initialize pyttsx3 engine."""
        try:
            import pyttsx3
            self.engine = pyttsx3.init()
            # Configure voice properties
            self.engine.setProperty('rate', 150)  # Speed
            self.engine.setProperty('volume', 0.8)  # Volume (0.0 to 1.0)
            
            # Try to set a female voice if available
            voices = self.engine.getProperty('voices')
            if voices:
                for voice in voices:
                    if 'female' in voice.name.lower() or 'zira' in voice.name.lower():
                        self.engine.setProperty('voice', voice.id)
                        break
            
            logger.info("TTS engine initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize TTS engine: {e}")
            self.engine = None
    
    def _worker(self):
        """Background worker thread that processes TTS queue."""
        while self.running:
            try:
                text = self.speech_queue.get(timeout=0.5)
                if text is None:  # Shutdown signal
                    break
                if self.engine:
                    logger.debug(f"TTS speaking: {text[:50]}...")
                    self.engine.say(text)
                    self.engine.runAndWait()
                    logger.debug("TTS finished speaking")
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"TTS error: {e}", exc_info=True)
    
    def start(self):
        """Start the TTS worker thread."""
        if not self.running and self.engine:
            self.running = True
            self.worker_thread = threading.Thread(target=self._worker, daemon=True)
            self.worker_thread.start()
            logger.info("TTS worker thread started")
    
    def speak(self, text: str, block: bool = False):
        """
        Queue text for speech.
        
        Args:
            text: Text to speak
            block: If True, wait for speech to complete (not recommended)
        """
        if not self.engine:
            logger.warning("TTS engine not available, printing instead")
            print(f"[TTS]: {text}")
            return
        
        if not self.running:
            logger.warning("TTS worker thread not running, starting it now")
            self.start()
        
        logger.debug(f"TTS queuing: {text[:50]}...")
        if block:
            # Direct call (blocks)
            self.engine.say(text)
            self.engine.runAndWait()
        else:
            # Queue for background thread
            self.speech_queue.put(text)
            logger.debug(f"TTS message queued successfully")
    
    def stop(self):
        """Stop the TTS worker thread."""
        if self.running:
            self.running = False
            self.speech_queue.put(None)  # Shutdown signal
            if self.worker_thread:
                self.worker_thread.join(timeout=1.0)

