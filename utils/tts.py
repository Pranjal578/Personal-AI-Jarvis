"""
utils/tts.py
────────────
Text-to-speech module for Nova.

Strategy (in priority order):
  1. gTTS (Google TTS) — high-quality, requires internet
  2. pyttsx3            — fully offline, lower quality but always works

Usage:
  from utils.tts import speak
  speak("Hello! I'm Nova, your personal AI assistant.")
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
import threading

logger = logging.getLogger(__name__)

# Limit TTS to concise responses (voice should be brief)
_MAX_TTS_CHARS = 500


def speak(text: str, *, blocking: bool = False) -> None:
    """
    Speak `text` aloud using gTTS (online) or pyttsx3 (offline).

    Args:
        text:     The text to speak. Long texts are truncated.
        blocking: If True, block until speech finishes. Default False
                  (speech plays in a background thread so the UI stays responsive).
    """
    if not text or not text.strip():
        return

    # Truncate to keep voice responses snappy
    if len(text) > _MAX_TTS_CHARS:
        text = text[:_MAX_TTS_CHARS].rsplit(" ", 1)[0] + "…"

    if blocking:
        _speak_sync(text)
    else:
        t = threading.Thread(target=_speak_sync, args=(text,), daemon=True)
        t.start()


def _speak_sync(text: str) -> None:
    """Internal: attempt gTTS, fall back to pyttsx3."""
    if _try_gtts(text):
        return
    _try_pyttsx3(text)


def _try_gtts(text: str) -> bool:
    """Attempt speech via gTTS. Falls back to PowerShell on Windows if pygame is unavailable. Returns True on success."""
    try:
        from gtts import gTTS

        tts = gTTS(text=text, lang="en", slow=False)

        # Write to a temp file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmp_path = f.name
            tts.save(tmp_path)

        # Method 1: Play via pygame if installed
        try:
            import pygame
            pygame.mixer.init()
            pygame.mixer.music.load(tmp_path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                pygame.time.wait(100)
            pygame.mixer.quit()
            os.unlink(tmp_path)
            return True
        except Exception as py_exc:
            # Method 2: On Windows, use PowerShell MediaPlayer to avoid external dependencies
            if os.name == "nt":
                try:
                    import subprocess
                    escaped_path = tmp_path.replace("\\", "\\\\")
                    ps_cmd = (
                        f"[void][System.Reflection.Assembly]::LoadWithPartialName('PresentationCore'); "
                        f"$m = New-Object System.Windows.Media.MediaPlayer; "
                        f"$m.Open('{escaped_path}'); "
                        f"$m.Play(); "
                        f"while ($m.NaturalDuration.HasTimeSpan -eq $false) {{ Start-Sleep -Milliseconds 50 }}; "
                        f"Start-Sleep -Seconds ($m.NaturalDuration.TimeSpan.TotalSeconds + 0.2)"
                    )
                    subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                        capture_output=True,
                        check=True
                    )
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    return True
                except Exception as ps_exc:
                    logger.warning("[tts] Windows PowerShell playback fallback failed: %s", ps_exc)

            # Cleanup temp file if playback failed
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise py_exc

    except Exception as exc:
        logger.warning("[tts] gTTS failed (%s), falling back to pyttsx3", exc)
        return False


def _try_pyttsx3(text: str) -> None:
    """Fallback: offline TTS via pyttsx3."""
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", 175)   # words per minute
        engine.setProperty("volume", 0.9)

        # Prefer a female voice if available
        voices = engine.getProperty("voices")
        for v in voices:
            if "female" in v.name.lower() or "zira" in v.name.lower():
                engine.setProperty("voice", v.id)
                break

        engine.say(text)
        engine.runAndWait()

    except Exception as exc:
        logger.error("[tts] pyttsx3 also failed: %s", exc)
