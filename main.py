"""
main.py
───────
Entry point for the Nova Personal AI Agent.

Startup sequence:
  1. Initialise SQLite database (create tables if missing).
  2. Build the LangGraph agent (loads Gemini + tools).
  3. Start the openwakeword voice listener as a background daemon thread.
  4. Launch the NiceGUI dashboard at http://localhost:8080.

Usage:
  python main.py

  # Or with uvicorn for production:
  uvicorn main:app --port 8080
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

load_dotenv()

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("nova")

_AGENT_NAME = os.getenv("AGENT_NAME", "Nova")

# Global reference to voice listener to allow manual triggering
voice_listener = None


def init() -> None:
    global voice_listener

    # ── Step 1: Database init ─────────────────────────────────────────────────
    from core.memory import init_db, cleanup_old_sessions
    init_db()
    logger.info("✅ SQLite database initialised")
    try:
        deleted_count = cleanup_old_sessions()
        if deleted_count > 0:
            logger.info("🧹 Cleaned up %d old unpinned sessions (>30 days)", deleted_count)
    except Exception as e:
        logger.warning("⚠️ Failed to clean up old sessions: %s", e)

    # ── Step 2: Build the agent ───────────────────────────────────────────────
    logger.info("🔧 Building LangGraph agent (Gemini + tools)…")
    from core.agent_engine import build_agent
    agent = build_agent()
    logger.info("✅ Agent ready")

    # Set agent in the UI module
    from ui.app import set_agent
    set_agent(agent)

    # ── Step 3: Start voice listener (daemon) ─────────────────────────────────
    from ui.app import voice_transcript_received
    from utils.audio_engine import VoiceListener

    voice_listener = VoiceListener(
        on_transcript=voice_transcript_received,
        status_callback=set_voice_voice_status_safe,
    )
    voice_listener.start()
    logger.info("🎤 Voice listener thread started (wake word: '%s')", os.getenv("WAKE_WORD", "hey_jarvis"))

    # ── Step 3.5: Start desktop orb ───────────────────────────────────────────
    try:
        from utils.orb_manager import start_orb
        start_orb()
    except Exception as e:
        logger.warning("⚠️ Failed to launch desktop orb: %s", e)


def main() -> None:
    from nicegui import app, ui

    # Register the initialization task to run once Uvicorn starts
    app.on_startup(init)
    
    # Register shutdown task to clean up the desktop orb subprocess
    from utils.orb_manager import stop_orb
    app.on_shutdown(stop_orb)

    # ── Step 4: Launch NiceGUI ────────────────────────────────────────────────
    from ui.app import setup_ui

    logger.info("🌐 Starting NiceGUI dashboard at http://localhost:8080")
    setup_ui()

    ui.run(
        title=f"{_AGENT_NAME} — Personal AI Agent",
        native=False,
        dark=True,
        reload=False,
        favicon="⚡",
        storage_secret=os.getenv("STORAGE_SECRET", "jarvis_secure_secret_key_12345"),
    )


def set_voice_voice_status_safe(text: str) -> None:
    """
    Bridge from the voice thread to the NiceGUI UI and Desktop Orb.
    NiceGUI requires status updates to happen via the event loop.
    """
    try:
        from ui.app import set_voice_status
        set_voice_status(text)
    except Exception:
        pass  # UI may not be fully initialised yet

    try:
        from utils.orb_manager import update_orb_status
        update_orb_status(text)
    except Exception:
        pass


def trigger_voice_manually() -> None:
    """Exposes a manual voice recording trigger for the desktop orb."""
    global voice_listener
    if voice_listener is not None:
        logger.info("[main] Manually triggering voice recording listener...")
        voice_listener.trigger_voice()


if __name__ == "__main__":
    main()
