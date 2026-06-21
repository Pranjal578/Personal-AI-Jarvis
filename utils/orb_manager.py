"""
utils/orb_manager.py
────────────────────
Manager module to start, stop, and send status updates to the standalone
desktop floating orb process.
"""

from __future__ import annotations

import logging
import os
import sys
import subprocess
import threading

logger = logging.getLogger("nova.orb_manager")

_orb_process: subprocess.Popen | None = None
_lock = threading.Lock()

def start_orb() -> None:
    """Start the floating desktop orb subprocess (python script or compiled executable)."""
    global _orb_process
    with _lock:
        if _orb_process is not None:
            # Check if still running
            if _orb_process.poll() is None:
                logger.debug("Desktop orb is already running")
                return
            else:
                _orb_process = None

        try:
            if getattr(sys, "frozen", False):
                # Running as a compiled PyInstaller package
                # Search in _MEIPASS extraction temp directory first, then fallback to executable folder
                base_dir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
                orb_exe = os.path.join(base_dir, "orb.exe")
                if not os.path.exists(orb_exe):
                    orb_exe = os.path.join(os.path.dirname(sys.executable), "orb.exe")
                
                logger.info("Starting compiled desktop orb: %s", orb_exe)
                _orb_process = subprocess.Popen(
                    [orb_exe],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1
                )
            else:
                # Running in development mode (raw Python scripts)
                current_dir = os.path.dirname(os.path.abspath(__file__))
                script_path = os.path.join(current_dir, "..", "ui", "orb.py")
                
                logger.info("Starting floating desktop orb process: %s", script_path)
                _orb_process = subprocess.Popen(
                    [sys.executable, script_path],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1
                )
            logger.info("✅ Floating desktop orb process started successfully (PID: %d)", _orb_process.pid)
        except Exception as exc:
            logger.error("Failed to start floating desktop orb: %s", exc)


def stop_orb() -> None:
    """Terminate the desktop orb process cleanly."""
    global _orb_process
    with _lock:
        if _orb_process is None:
            return
            
        logger.info("Stopping floating desktop orb...")
        try:
            # Close stdin first; this triggers the orb script's stdin reader EOF block to exit cleanly
            if _orb_process.stdin:
                _orb_process.stdin.close()
                
            # Wait up to 1 second for clean exit
            _orb_process.wait(timeout=1.0)
            logger.info("✅ Desktop orb stopped cleanly")
        except subprocess.TimeoutExpired:
            # Force kill if hung
            try:
                _orb_process.terminate()
                _orb_process.kill()
                logger.warning("⚠️ Desktop orb killed forcibly")
            except Exception:
                pass
        except Exception as e:
            logger.error("Error stopping desktop orb: %s", e)
        finally:
            _orb_process = None


def update_orb_status(status: str) -> None:
    """Send status text updates to the orb process standard input."""
    global _orb_process
    if _orb_process is None:
        return
        
    try:
        if _orb_process.poll() is not None:
            # Process terminated, reset variable
            logger.warning("Desktop orb process died unexpectedly")
            stop_orb()
            return
            
        if _orb_process.stdin:
            _orb_process.stdin.write(f"{status}\n")
            _orb_process.stdin.flush()
    except Exception as exc:
        logger.warning("Failed to send status update to desktop orb: %s", exc)
