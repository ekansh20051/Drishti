"""Camera controller with QR code detection and guidance."""
import cv2
import numpy as np
import logging
import time
import os
import sys
import tempfile
from typing import Optional, Tuple, Dict

# Patch pyzbar's library finder to locate zbar on macOS Homebrew
if sys.platform == 'darwin':
    import ctypes
    import ctypes.util
    
    homebrew_lib_path = '/opt/homebrew/lib/libzbar.dylib'
    if os.path.exists(homebrew_lib_path):
        # Monkey-patch find_library to check Homebrew location
        original_find_library = ctypes.util.find_library
        
        def patched_find_library(name):
            if name == 'zbar':
                # Check Homebrew location first
                if os.path.exists(homebrew_lib_path):
                    return homebrew_lib_path
            # Fall back to original behavior
            return original_find_library(name)
        
        ctypes.util.find_library = patched_find_library

try:
    from pyzbar.pyzbar import decode as pyzbar_decode
except ImportError as e:
    # If zbar library not found, provide helpful error
    if 'zbar' in str(e).lower():
        raise ImportError(
            "Unable to find zbar shared library.\n"
            "Please ensure zbar is installed: brew install zbar\n"
            "If already installed, try running with: ./run.sh"
        ) from e
    raise

from .utils import throttle, parse_upi_payload

logger = logging.getLogger(__name__)


class SuppressZbarWarnings:
    """Context manager to suppress zbar library warnings."""
    def __enter__(self):
        # Redirect stderr to devnull to suppress zbar warnings
        self.original_stderr = sys.stderr
        try:
            sys.stderr = open(os.devnull, 'w')
        except:
            pass  # If we can't suppress, continue anyway
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        # Restore stderr
        try:
            if hasattr(self, 'original_stderr'):
                sys.stderr.close()
                sys.stderr = self.original_stderr
        except:
            pass


class QRScanner:
    """QR code scanner with visual guidance."""
    
    def __init__(self, tts, debug: bool = False):
        """
        Initialize QR scanner.
        
        Args:
            tts: TTS instance for audio guidance
            debug: If True, show debug overlays
        """
        self.tts = tts
        self.debug = debug
        self.camera = None
        self.running = False
        self.locked_qr = None
        self.locked_frames = 0
        self.lock_threshold_frames = 3  # ~0.1-0.2s at 30fps (very fast locking)
        self.last_guidance_time = 0
        self.guidance_interval = 1.5  # Minimum seconds between guidance
        self.acceptance_box_margin = 0.15  # ±15% of frame width (more lenient)
        self.min_qr_area = 1000  # Minimum QR area in pixels (very low for better detection)
        self.max_qr_area = 300000  # Maximum QR area (very high, accept almost any size)
        self.locked_snapshot_path: Optional[str] = None  # Path to saved QR snapshot when locked
        self.last_frame: Optional[np.ndarray] = None  # Last frame captured for receipt snapshot
    
    def _save_qr_snapshot(self, frame, qr_info: Dict) -> Optional[str]:
        """Save a clear snapshot of the frame (QR region with padding) to a temp file. Returns path or None."""
        try:
            rect = qr_info['rect']
            h, w = frame.shape[:2]
            # Add padding around QR (30% on each side) for a clear view
            pad = max(30, int(0.3 * max(rect.width, rect.height)))
            x1 = max(0, rect.left - pad)
            y1 = max(0, rect.top - pad)
            x2 = min(w, rect.left + rect.width + pad)
            y2 = min(h, rect.top + rect.height + pad)
            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                crop = frame  # fallback to full frame
            fd, path = tempfile.mkstemp(suffix='.jpg', prefix='netrapay_qr_')
            os.close(fd)
            cv2.imwrite(path, crop)
            logger.info(f"✅ QR snapshot automatically saved: {path}")
            logger.info(f"   Snapshot will be sent to configured number after payment confirmation")
            return path
        except Exception as e:
            logger.warning(f"Failed to save QR snapshot: {e}")
            return None
    
    def _init_camera(self):
        """Initialize camera."""
        try:
            self.camera = cv2.VideoCapture(0)
            if not self.camera.isOpened():
                raise RuntimeError("Camera not available")
            
            # Set camera properties
            self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            
            logger.info("Camera initialized successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to initialize camera: {e}")
            return False
    
    def _detect_qr(self, frame) -> Optional[Dict]:
        """
        Detect QR codes in frame, including those with logos in center (PhonePe, GPay).
        
        Returns:
            Dict with 'data', 'rect', 'center', 'area' or None
        """
        try:
            # Convert to grayscale for better detection
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            
            # Suppress zbar warnings during decoding
            with SuppressZbarWarnings():
                decoded = None
                
                # Method 1: Try direct grayscale (works for clean QR codes)
                decoded = pyzbar_decode(gray)
                
                # Method 2: If no QR found, try with different thresholding methods
                if not decoded:
                    # Binary threshold
                    _, thresh = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
                    decoded = pyzbar_decode(thresh)
                
                # Method 3: Adaptive thresholding (better for varying lighting)
                if not decoded:
                    thresh = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                                  cv2.THRESH_BINARY, 11, 2)
                    decoded = pyzbar_decode(thresh)
                
                # Method 4: Otsu's thresholding (automatic threshold selection)
                if not decoded:
                    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                    decoded = pyzbar_decode(thresh)
                
                # Method 5: Morphological operations to enhance QR code (helps with logos)
                if not decoded:
                    # Apply morphological closing to fill gaps
                    kernel = np.ones((3, 3), np.uint8)
                    closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
                    decoded = pyzbar_decode(closed)
                
                # Method 6: High contrast enhancement (helps with logos in center)
                if not decoded:
                    # Increase contrast
                    alpha = 1.5  # Contrast control
                    beta = 30    # Brightness control
                    enhanced = cv2.convertScaleAbs(gray, alpha=alpha, beta=beta)
                    decoded = pyzbar_decode(enhanced)
                
                # Method 7: Gaussian blur + threshold (smooths logo interference)
                if not decoded:
                    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
                    _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                    decoded = pyzbar_decode(thresh)
                
                # Method 8: Multiple scale attempts (resize and try)
                if not decoded:
                    # Try at different scales - sometimes logos interfere less at different sizes
                    for scale in [0.8, 1.2, 1.5]:
                        h, w = gray.shape
                        resized = cv2.resize(gray, (int(w * scale), int(h * scale)))
                        decoded = pyzbar_decode(resized)
                        if decoded:
                            break
                
                # Method 9: Invert and try (some QR codes work better inverted)
                if not decoded:
                    inverted = cv2.bitwise_not(gray)
                    decoded = pyzbar_decode(inverted)
                    if not decoded:
                        _, thresh_inv = cv2.threshold(inverted, 127, 255, cv2.THRESH_BINARY)
                        decoded = pyzbar_decode(thresh_inv)
            
            if decoded:
                # Filter for QR codes only (ignore other barcode types)
                qr_codes = [qr for qr in decoded if qr.type == 'QRCODE']
                if not qr_codes:
                    # If no QRCODE type found, use first result anyway (might be QR but misidentified)
                    qr_codes = decoded
                    logger.debug(f"No QRCODE type found, using first decoded result: {decoded[0].type}")
                
                if qr_codes:
                    # Use first QR code found
                    qr = qr_codes[0]
                    try:
                        data = qr.data.decode('utf-8')
                    except:
                        try:
                            data = qr.data.decode('latin-1')
                        except:
                            data = str(qr.data)
                    
                    rect = qr.rect
                    center = (rect.left + rect.width // 2, rect.top + rect.height // 2)
                    area = rect.width * rect.height
                    
                    logger.info(f"✅ QR detected: area={area}, center={center}, type={qr.type}, data_length={len(data)}")
                    
                    return {
                        'data': data,
                        'rect': rect,
                        'center': center,
                        'area': area
                    }
        except Exception as e:
            logger.debug(f"QR detection error: {e}")
        
        return None
    
    @throttle(1.5)  # Throttle guidance to max once per 1.5s
    def _provide_guidance(self, qr_center: Tuple[int, int], frame_center: Tuple[int, int], 
                         qr_area: int, frame_width: int, frame_height: int):
        """Provide audio guidance to center QR code."""
        dx = qr_center[0] - frame_center[0]
        dy = qr_center[1] - frame_center[1]
        
        # Normalize to percentage
        dx_pct = abs(dx) / frame_width
        dy_pct = abs(dy) / frame_height
        
        # Check if too small (far away)
        if qr_area < self.min_qr_area:
            self.tts.speak("Move closer")
            return
        
        # Check if too large (too close)
        if qr_area > self.max_qr_area:
            self.tts.speak("Move back")
            return
        
        # Horizontal guidance
        if dx_pct > 0.15:  # More than 15% off center
            if dx > 0:
                self.tts.speak("Move left")
            else:
                self.tts.speak("Move right")
            return
        
        # Vertical guidance (if significantly off)
        if dy_pct > 0.15:
            if dy > 0:
                self.tts.speak("Move down")
            else:
                self.tts.speak("Move up")
    
    def _is_qr_locked(self, qr_info: Dict, frame_width: int, frame_height: int) -> bool:
        """Check if QR is in acceptance zone."""
        frame_center = (frame_width // 2, frame_height // 2)
        qr_center = qr_info['center']
        
        dx = abs(qr_center[0] - frame_center[0]) / frame_width
        dy = abs(qr_center[1] - frame_center[1]) / frame_height
        
        # Check if within acceptance box (more lenient now)
        area_ok = self.min_qr_area <= qr_info['area'] <= self.max_qr_area
        position_ok = dx < self.acceptance_box_margin and dy < self.acceptance_box_margin
        
        in_acceptance = area_ok and position_ok
        
        logger.debug(f"Lock check: area_ok={area_ok} ({qr_info['area']}), position_ok={position_ok} (dx={dx:.3f}, dy={dy:.3f})")
        
        return in_acceptance
    
    def _draw_overlay(self, frame, qr_info: Optional[Dict], frame_width: int, frame_height: int):
        """Draw debug overlay on frame."""
        frame_center = (frame_width // 2, frame_height // 2)
        
        # Draw acceptance box
        box_size = int(min(frame_width, frame_height) * self.acceptance_box_margin * 2)
        box_top_left = (frame_center[0] - box_size // 2, frame_center[1] - box_size // 2)
        box_bottom_right = (frame_center[0] + box_size // 2, frame_center[1] + box_size // 2)
        
        cv2.rectangle(frame, box_top_left, box_bottom_right, (0, 255, 0), 2)
        
        if qr_info:
            rect = qr_info['rect']
            center = qr_info['center']
            
            # Draw QR bounding box
            cv2.rectangle(frame, 
                         (rect.left, rect.top),
                         (rect.left + rect.width, rect.top + rect.height),
                         (0, 255, 0), 2)
            
            # Draw center point
            cv2.circle(frame, center, 5, (0, 255, 0), -1)
            
            # Draw arrow indicating required movement
            dx = center[0] - frame_center[0]
            dy = center[1] - frame_center[1]
            
            arrow_length = 50
            if abs(dx) > frame_width * 0.15:
                # Horizontal arrow
                arrow_x = frame_center[0] + (arrow_length if dx > 0 else -arrow_length)
                cv2.arrowedLine(frame, frame_center, (arrow_x, frame_center[1]), 
                              (0, 0, 255), 5, tipLength=0.3)
            
            if abs(dy) > frame_height * 0.15:
                # Vertical arrow
                arrow_y = frame_center[1] + (arrow_length if dy > 0 else -arrow_length)
                cv2.arrowedLine(frame, frame_center, (frame_center[0], arrow_y), 
                              (0, 0, 255), 5, tipLength=0.3)
            
            # Show QR text (truncated)
            qr_text = qr_info['data'][:30] + "..." if len(qr_info['data']) > 30 else qr_info['data']
            cv2.putText(frame, qr_text, (rect.left, rect.top - 10),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    
    def scan_until_locked(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Scan for QR code until one is locked.
        
        Returns:
            (qr_data, snapshot_path): QR code data string and path to saved snapshot, or (None, None) if cancelled
        """
        if not self._init_camera():
            return None
        
        self.running = True
        self.locked_qr = None
        self.locked_frames = 0
        
        logger.info("Starting QR scan")
        self.tts.speak("Camera opened. Point camera at QR code.")
        
        window_name = "Drishti - QR Scanner (Press SPACE to capture, 'q' to cancel)"
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, 1280, 720)
        
        try:
            while self.running:
                ret, frame = self.camera.read()
                if not ret:
                    logger.error("Failed to read frame")
                    break
                
                # Keep last frame for receipt capture
                self.last_frame = frame.copy()
                
                frame_height, frame_width = frame.shape[:2]
                frame_center = (frame_width // 2, frame_height // 2)
                
                # Detect QR
                qr_info = self._detect_qr(frame)
                
                if qr_info:
                    logger.info(f"QR detected: {qr_info['data'][:50]}...")
                    logger.info(f"QR area: {qr_info['area']}, center: {qr_info['center']}")
                    
                    # Check if locked
                    is_locked = self._is_qr_locked(qr_info, frame_width, frame_height)
                    logger.debug(f"QR locked check: {is_locked}")
                    
                    if is_locked:
                        self.locked_frames += 1
                        logger.info(f"QR in acceptance zone: {self.locked_frames}/{self.lock_threshold_frames}")
                        if self.locked_frames >= self.lock_threshold_frames:
                            # QR is locked – save snapshot and exit
                            self.locked_qr = qr_info['data']
                            self.locked_snapshot_path = self._save_qr_snapshot(frame, qr_info)
                            logger.info(f"✅ QR LOCKED: {self.locked_qr[:50]}...")
                            self.tts.speak("QR code detected and locked")
                            break
                    else:
                        # Reset lock counter if moved out of acceptance zone
                        if self.locked_frames > 0:
                            logger.debug("QR moved out of acceptance zone, resetting counter")
                        self.locked_frames = 0
                        # Provide guidance
                        self._provide_guidance(qr_info['center'], frame_center,
                                             qr_info['area'], frame_width, frame_height)
                else:
                    self.locked_frames = 0
                    # Show message if no QR detected
                    cv2.putText(frame, "No QR code detected - Point camera at QR code", (10, 30),
                               cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
                
                # Always draw overlay in debug mode, or when QR is detected
                if self.debug or qr_info:
                    self._draw_overlay(frame, qr_info, frame_width, frame_height)
                else:
                    # Show instructions when no QR detected
                    cv2.putText(frame, "Point camera at QR code", (frame_width//2 - 200, frame_height//2),
                               cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
                    cv2.putText(frame, "Press SPACE to capture | 'q' to cancel", (10, frame_height - 20),
                               cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                
                # Show QR info if detected
                if qr_info:
                    status_text = f"QR Detected! Lock: {self.locked_frames}/{self.lock_threshold_frames} (Press SPACE to capture)"
                    cv2.putText(frame, status_text, (10, 60),
                               cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                
                # Show frame
                cv2.imshow(window_name, frame)
                
                # Check for exit or manual capture
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q') or key == 27:  # 'q' or ESC
                    logger.info("QR scan cancelled by user")
                    self.running = False
                    break
                elif key == ord(' ') and qr_info:  # Spacebar to manually capture QR
                    logger.info("Manual QR capture triggered by user")
                    self.locked_qr = qr_info['data']
                    self.locked_snapshot_path = self._save_qr_snapshot(frame, qr_info)
                    self.tts.speak("QR code captured")
                    break
        
        finally:
            cv2.destroyAllWindows()
            # Don't release camera yet - keep it open for receipt capture
            # Camera will be released when scanner is garbage collected or explicitly closed
            self.running = False
        
        return self.locked_qr, self.locked_snapshot_path
    
    def capture_receipt_snapshot(self) -> Optional[str]:
        """
        Capture receipt snapshot from last frame and save to outbox/.
        
        Returns:
            Path to saved receipt snapshot or None if failed
        """
        if self.last_frame is None:
            logger.warning("No frame available for receipt snapshot")
            return None
        
        try:
            # Ensure outbox directory exists
            outbox_dir = "outbox"
            os.makedirs(outbox_dir, exist_ok=True)
            
            # Generate timestamp-based filename
            timestamp = int(time.time())
            receipt_path = os.path.join(outbox_dir, f"receipt_{timestamp}.jpg")
            
            # Save frame
            cv2.imwrite(receipt_path, self.last_frame)
            logger.info(f"Receipt snapshot saved: {receipt_path}")
            
            return receipt_path
        except Exception as e:
            logger.error(f"Failed to capture receipt snapshot: {e}")
            return None
    
    def close(self):
        """Explicitly close camera and release resources."""
        if self.camera:
            self.camera.release()
            self.camera = None

