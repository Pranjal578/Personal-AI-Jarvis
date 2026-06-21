"""
utils/tts.py
────────────
Text-to-speech module for Jarvis.

Strategy (in priority order):
  1. gTTS (Google TTS) — high-quality, requires internet
  2. pyttsx3            — fully offline, lower quality but always works
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading

logger = logging.getLogger(__name__)

# Limit TTS to concise responses (voice should be brief)
_MAX_TTS_CHARS = 500

# Tracks the currently active subprocess for PowerShell playback (to enable interruption)
_current_process: subprocess.Popen | None = None
_current_process_lock = threading.Lock()
_pyttsx3_engine = None


def is_hindi(text: str) -> bool:
    """Detect if the text contains Devanagari (Hindi) characters."""
    return any("\u0900" <= char <= "\u097f" for char in text)


def stop_speech() -> None:
    """Immediately stop any active speech playback."""
    global _current_process, _pyttsx3_engine
    
    # 1. Kill active PowerShell audio playback process
    with _current_process_lock:
        if _current_process is not None:
            try:
                logger.info("[tts] Stopping active audio playback process...")
                _current_process.terminate()
                _current_process.kill()
            except Exception as e:
                logger.debug("[tts] Error stopping process: %s", e)
            _current_process = None

    # 2. Stop Pygame mixer if it is playing
    try:
        import pygame
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            pygame.mixer.music.stop()
            pygame.mixer.quit()
    except Exception:
        pass

    # 3. Stop pyttsx3 speech
    if _pyttsx3_engine is not None:
        try:
            _pyttsx3_engine.stop()
        except Exception:
            pass


def speak(text: str, *, blocking: bool = False) -> None:
    """
    Speak `text` aloud using gTTS (online) or pyttsx3 (offline).
    Detects language (English/Hindi) and configures the TTS engine accordingly.

    Args:
        text:     The text to speak. Long texts are truncated.
        blocking: If True, block until speech finishes. Default False.
    """
    if not text or not text.strip():
        return

    # Truncate to keep voice responses snappy
    if len(text) > _MAX_TTS_CHARS:
        text = text[:_MAX_TTS_CHARS].rsplit(" ", 1)[0] + "…"

    # Stop any current speech before starting new speech
    stop_speech()

    if blocking:
        _speak_sync(text)
    else:
        t = threading.Thread(target=_speak_sync, args=(text,), daemon=True)
        t.start()


def _speak_sync(text: str) -> None:
    """Internal: attempt ElevenLabs, then gTTS, fall back to pyttsx3."""
    # Notify speaking status
    try:
        from main import set_voice_voice_status_safe
        set_voice_voice_status_safe("Speaking...")
    except Exception:
        pass

    try:
        if _try_elevenlabs(text):
            return
        if _try_gtts(text):
            return
        _try_pyttsx3(text)
    finally:
        # Notify back to listening status
        try:
            from main import set_voice_voice_status_safe
            wake_word = os.getenv("WAKE_WORD", "hey_jarvis")
            set_voice_voice_status_safe(f"Listening for '{wake_word.replace('_', ' ').title()}'…")
        except Exception:
            pass


def _play_audio_file(tmp_path: str) -> bool:
    """Helper to play audio file (pygame or Windows PowerShell) and clean up."""
    global _current_process
    try:
        import pygame
        pygame.mixer.init()
        pygame.mixer.music.load(tmp_path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.wait(100)
        pygame.mixer.quit()
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return True
    except Exception as py_exc:
        # On Windows, use PowerShell MediaPlayer to avoid external dependencies
        if os.name == "nt":
            try:
                escaped_path = tmp_path.replace("\\", "\\\\")
                ps_cmd = (
                    f"[void][System.Reflection.Assembly]::LoadWithPartialName('PresentationCore'); "
                    f"$m = New-Object System.Windows.Media.MediaPlayer; "
                    f"$m.Open('{escaped_path}'); "
                    f"$m.Play(); "
                    f"while ($m.NaturalDuration.HasTimeSpan -eq $false) {{ Start-Sleep -Milliseconds 50 }}; "
                    f"Start-Sleep -Seconds ($m.NaturalDuration.TimeSpan.TotalSeconds + 0.2)"
                )
                
                with _current_process_lock:
                    _current_process = subprocess.Popen(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
                
                # Wait for playback to finish (or be interrupted)
                _current_process.wait()
                
                with _current_process_lock:
                    _current_process = None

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
        return False


def _try_elevenlabs(text: str) -> bool:
    """Attempt speech via ElevenLabs API using ELEVENLABS_API_KEY."""
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key or "your_elevenlabs_api_key" in api_key:
        return False

    try:
        import requests

        # Voice ID: Rachel (21m00Tcm4TlvDq8ikWAM) - highly natural multilingual voice
        voice_id = "21m00Tcm4TlvDq8ikWAM"
        model_id = "eleven_multilingual_v2" if is_hindi(text) else "eleven_monolingual_v1"
        
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        headers = {
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
            "xi-api-key": api_key
        }
        data = {
            "text": text,
            "model_id": model_id,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75
            }
        }
        
        response = requests.post(url, json=data, headers=headers, timeout=15)
        if response.status_code != 200:
            logger.warning("[tts] ElevenLabs API error %d: %s", response.status_code, response.text)
            return False
            
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmp_path = f.name
            f.write(response.content)

        logger.info("[tts] ElevenLabs speaking successfully")
        return _play_audio_file(tmp_path)
    except Exception as e:
        logger.warning("[tts] ElevenLabs TTS failed: %s", e)
        return False


def _try_gtts(text: str) -> bool:
    """Attempt speech via gTTS. Falls back to PowerShell on Windows if pygame is unavailable. Returns True on success."""
    try:
        from gtts import gTTS

        # Detect language (hi for Hindi, en for English)
        lang = "hi" if is_hindi(text) else "en"
        logger.info("[tts] gTTS speaking in lang=%s", lang)

        tts = gTTS(text=text, lang=lang, slow=False)

        # Write to a temp file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmp_path = f.name
            tts.save(tmp_path)

        return _play_audio_file(tmp_path)

    except Exception as exc:
        logger.warning("[tts] gTTS failed (%s), falling back to pyttsx3", exc)
        return False


def _try_pyttsx3(text: str) -> None:
    """Fallback: offline TTS via pyttsx3."""
    global _pyttsx3_engine
    try:
        import pyttsx3

        _pyttsx3_engine = pyttsx3.init()
        _pyttsx3_engine.setProperty("rate", 175)   # words per minute
        _pyttsx3_engine.setProperty("volume", 0.9)

        # Set language voice properties
        voices = _pyttsx3_engine.getProperty("voices")
        selected_voice = None

        if is_hindi(text):
            # Attempt to find an installed Hindi voice
            for v in voices:
                langs = getattr(v, "languages", [])
                if any(lang in langs for lang in ["hi", "hi-IN", "hi_IN"]) or "hindi" in v.name.lower():
                    selected_voice = v.id
                    break
        
        if not selected_voice:
            # Fallback to English female voice
            for v in voices:
                if "female" in v.name.lower() or "zira" in v.name.lower():
                    selected_voice = v.id
                    break

        if selected_voice:
            _pyttsx3_engine.setProperty("voice", selected_voice)

        _pyttsx3_engine.say(text)
        _pyttsx3_engine.runAndWait()

    except Exception as exc:
        logger.error("[tts] pyttsx3 also failed: %s", exc)
    finally:
        _pyttsx3_engine = None
