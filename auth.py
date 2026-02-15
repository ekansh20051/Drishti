"""Authentication via 4-quadrant hover sequence."""
import logging
import threading
import time
import sys

logger = logging.getLogger(__name__)

# Check if tkinter is available by testing in a subprocess
# This prevents crashes from affecting the main process
TKINTER_AVAILABLE = False
try:
    import subprocess
    result = subprocess.run(
        [sys.executable, '-c', 'import tkinter as tk; w = tk.Tk(); w.destroy()'],
        capture_output=True,
        timeout=2
    )
    if result.returncode == 0:
        TKINTER_AVAILABLE = True
        import tkinter as tk
    else:
        logger.warning("Tkinter test failed. Using console-based authentication.")
except Exception as e:
    logger.warning(f"Tkinter not available: {e}. Using console-based authentication.")

from .utils import play_beep


class Authenticator:
    """Full-screen authentication with 4-quadrant sequence."""
    
    # Required sequence: Top-Left, Top-Right, Bottom-Left, Bottom-Right
    REQUIRED_SEQUENCE = ['TL', 'TR', 'BL', 'BR']
    
    def __init__(self, debug: bool = False):
        """
        Initialize authenticator.
        
        Args:
            debug: If True, show quadrant outlines
        """
        self.debug = debug
        self.window = None
        self.current_sequence = []
        self.sequence_start_time = None
        self.timeout_seconds = 20
        self.last_activity_time = None
        self.result_queue = None
        self.result_thread = None
        self.completed = False
    
    def _create_quadrant(self, parent, row, col, label):
        """Create an invisible quadrant widget."""
        frame = tk.Frame(
            parent,
            bg='black',
            highlightthickness=2 if self.debug else 0,
            highlightbackground='gray' if self.debug else 'black',
            highlightcolor='gray' if self.debug else 'black'
        )
        frame.grid(row=row, column=col, sticky='nsew', padx=0, pady=0)
        
        # Make it respond to mouse events
        def on_enter(event):
            if not self.completed:
                self._handle_quadrant_hover(label)
        
        def on_click(event):
            if not self.completed:
                self._handle_quadrant_hover(label)
        
        frame.bind('<Enter>', on_enter)
        frame.bind('<Button-1>', on_click)
        frame.bind('<Motion>', on_enter)
        
        # Make child widgets also respond
        for child in frame.winfo_children():
            child.bind('<Enter>', on_enter)
            child.bind('<Button-1>', on_click)
        
        return frame
    
    def _handle_quadrant_hover(self, quadrant_label):
        """Handle when user hovers/clicks a quadrant."""
        current_time = time.time()
        self.last_activity_time = current_time
        
        # Play beep for feedback
        play_beep(frequency=120, duration_ms=100)
        
        # Check if this is the next expected quadrant
        expected_index = len(self.current_sequence)
        if expected_index < len(self.REQUIRED_SEQUENCE):
            expected = self.REQUIRED_SEQUENCE[expected_index]
            
            if quadrant_label == expected:
                # Correct step
                self.current_sequence.append(quadrant_label)
                logger.info(f"Correct step {len(self.current_sequence)}/{len(self.REQUIRED_SEQUENCE)}: {quadrant_label}")
                
                # Check if sequence is complete
                if len(self.current_sequence) == len(self.REQUIRED_SEQUENCE):
                    self._on_success()
            else:
                # Wrong step, reset
                logger.warning(f"Wrong quadrant: expected {expected}, got {quadrant_label}. Resetting.")
                self._on_error()
        else:
            # Sequence already complete or too many steps
            pass
    
    def _on_success(self):
        """Handle successful authentication."""
        self.completed = True
        logger.info("Authentication successful")
        
        # Play success beep
        play_beep(frequency=200, duration_ms=150)
        
        # Close window after brief delay
        if self.window:
            self.window.after(500, self._close_window, True)
    
    def _on_error(self):
        """Handle authentication error."""
        self.current_sequence = []
        logger.warning("Authentication failed, resetting sequence")
        
        # Play error beep (different frequency)
        play_beep(frequency=80, duration_ms=200)
        
        # TTS will be handled by caller
    
    def _close_window(self, success: bool):
        """Close the authentication window."""
        if self.window:
            self.window.destroy()
            self.window = None
        
        if self.result_queue is not None:
            self.result_queue.put("AUTH_SUCCESS" if success else "AUTH_FAILED")
    
    def _timeout_check(self):
        """Check for timeout in background thread."""
        while self.window and not self.completed:
            if self.last_activity_time:
                elapsed = time.time() - self.last_activity_time
                if elapsed > self.timeout_seconds:
                    logger.warning("Authentication timeout")
                    self.completed = True
                    if self.window:
                        self.window.after(0, self._close_window, False)
                    break
            time.sleep(0.5)
    
    def _console_authenticate(self) -> bool:
        """Console-based authentication fallback when Tkinter is unavailable."""
        print("\n" + "="*60)
        print("NETRAPAY AUTHENTICATION")
        print("="*60)
        print("\nEnter the 4-quadrant sequence:")
        print("  TL = Top-Left")
        print("  TR = Top-Right")
        print("  BL = Bottom-Left")
        print("  BR = Bottom-Right")
        print("\nRequired sequence: TL -> TR -> BL -> BR")
        print("="*60 + "\n")
        
        sequence = []
        start_time = time.time()
        
        for i, expected in enumerate(self.REQUIRED_SEQUENCE):
            remaining = self.timeout_seconds - (time.time() - start_time)
            if remaining <= 0:
                print("\n❌ Authentication timeout!")
                return False
            
            quadrant_names = {'TL': 'Top-Left', 'TR': 'Top-Right', 
                            'BL': 'Bottom-Left', 'BR': 'Bottom-Right'}
            print(f"Step {i+1}/4: Enter {quadrant_names[expected]} ({expected}): ", end='', flush=True)
            
            try:
                import select
                import sys
                if sys.platform != 'win32':
                    # Unix: use select for timeout
                    if select.select([sys.stdin], [], [], remaining)[0]:
                        user_input = input().strip().upper()
                    else:
                        print("\n❌ Authentication timeout!")
                        return False
                else:
                    # Windows: simple input
                    user_input = input().strip().upper()
            except:
                user_input = input().strip().upper()
            
            if user_input == expected:
                sequence.append(user_input)
                play_beep(frequency=120, duration_ms=100)
                print(f"✓ Correct! ({len(sequence)}/4)")
            else:
                print(f"✗ Wrong! Expected {expected}, got {user_input}. Resetting...")
                play_beep(frequency=80, duration_ms=200)
                return False
        
        if len(sequence) == len(self.REQUIRED_SEQUENCE):
            play_beep(frequency=200, duration_ms=150)
            print("\n✅ Authentication successful!")
            return True
        return False
    
    def authenticate(self, result_queue) -> bool:
        """
        Show authentication window and wait for result.
        
        Args:
            result_queue: Queue to put result ("AUTH_SUCCESS" or "AUTH_FAILED")
            
        Returns:
            True if authentication successful, False otherwise
        """
        self.result_queue = result_queue
        self.current_sequence = []
        self.completed = False
        self.sequence_start_time = time.time()
        self.last_activity_time = time.time()
        
        # If Tkinter is not available, use console fallback
        if not TKINTER_AVAILABLE:
            logger.warning("Tkinter unavailable, using console-based authentication")
            success = self._console_authenticate()
            if self.result_queue is not None:
                self.result_queue.put("AUTH_SUCCESS" if success else "AUTH_FAILED")
            return success
        
        # Create full-screen window with error handling
        try:
            self.window = tk.Tk()
        except Exception as e:
            logger.error(f"Failed to create Tkinter window: {e}. Using console fallback.")
            success = self._console_authenticate()
            if self.result_queue is not None:
                self.result_queue.put("AUTH_SUCCESS" if success else "AUTH_FAILED")
            return success
        
        try:
            self.window.title("NetraPay Authentication")
            self.window.configure(bg='black')
            
            # Remove window decorations and make fullscreen via geometry
            self.window.overrideredirect(True)  # Remove title bar
            
            # Get screen dimensions and set window to full screen
            screen_width = self.window.winfo_screenwidth()
            screen_height = self.window.winfo_screenheight()
            self.window.geometry(f"{screen_width}x{screen_height}+0+0")
            
            # Make it on top (with error handling)
            try:
                self.window.attributes('-topmost', True)
            except Exception as e:
                logger.warning(f"Could not set topmost: {e}")
            
            # Lift window to front
            self.window.lift()
            self.window.focus_force()
        except Exception as e:
            logger.error(f"Failed to configure window: {e}")
            if self.window:
                try:
                    self.window.destroy()
                except:
                    pass
            if self.result_queue is not None:
                self.result_queue.put("AUTH_FAILED")
            return False
        
        # Configure grid to fill screen
        self.window.grid_rowconfigure(0, weight=1)
        self.window.grid_rowconfigure(1, weight=1)
        self.window.grid_columnconfigure(0, weight=1)
        self.window.grid_columnconfigure(1, weight=1)
        
        # Create 4 quadrants
        self._create_quadrant(self.window, 0, 0, 'TL')  # Top-Left
        self._create_quadrant(self.window, 0, 1, 'TR')  # Top-Right
        self._create_quadrant(self.window, 1, 0, 'BL')  # Bottom-Left
        self._create_quadrant(self.window, 1, 1, 'BR')  # Bottom-Right
        
        # Start timeout checker
        self.result_thread = threading.Thread(target=self._timeout_check, daemon=True)
        self.result_thread.start()
        
        # Run window (blocks until closed)
        self.window.mainloop()
        
        return self.completed

