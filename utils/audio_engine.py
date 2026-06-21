"""
utils/audio_engine.py
──────────────────────
Always-on voice listener for Nova — powered by OpenWakeWord (free, no API key).

Pipeline:
  1. sounddevice streams microphone audio continuously at 16 kHz.
  2. openwakeword monitors each audio chunk for the configured wake word.
  3. On wake word detection → records until silence (energy-based VAD).
  4. faster-whisper transcribes the captured audio locally (no cloud).
  5. Transcribed text is passed to the provided callback (process_input).

Setup (no API key required):
  - pip install openwakeword sounddevice faster-whisper numpy
  - Set WAKE_WORD in .env to one of the built-in openwakeword models:
      hey_jarvis  (default — say "Hey Jarvis")
      alexa       (say "Alexa")
      hey_mycroft (say "Hey Mycroft")
      hey_rhasspy (say "Hey Rhasspy")
  - Models are downloaded automatically on first run (~5 MB each).
  - Set WHISPER_MODEL in .env: tiny | base (default) | small

Usage:
  from utils.audio_engine import VoiceListener
  listener = VoiceListener(on_transcript=my_callback)
  listener.start()   # daemon thread
  listener.stop()    # graceful shutdown
"""

from __future__ import annotations

import logging
import os
import struct
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
# Available built-in wake words (openwakeword pre-trained):
#   hey_jarvis | alexa | hey_mycroft | hey_rhasspy | current_time | timer | weather
_WAKE_WORD      = os.getenv("WAKE_WORD", "hey_jarvis")
_WHISPER_MODEL  = os.getenv("WHISPER_MODEL", "base")   # tiny / base / small
_SAMPLE_RATE    = 16000   # openwakeword requires 16 kHz
_CHUNK_FRAMES   = 1280    # ~80 ms at 16 kHz (openwakeword default)
_OWW_THRESHOLD  = float(os.getenv("WAKE_WORD_THRESHOLD", "0.5"))  # 0–1 confidence
_RECORD_MAX_SEC = 30.0
_SILENCE_SEC    = 2.0
_ENERGY_THRESH  = 300     # RMS threshold for speech vs silence


class VoiceListener(threading.Thread):
    """
    Background daemon thread that listens for a wake word (via openwakeword)
    and transcribes voice commands using faster-whisper. Fully local — no
    API keys needed.

    Args:
        on_transcript: Callback called with transcribed text whenever a
                       voice command is captured.
        status_callback: Optional callback(str) for UI status updates.
    """

    def __init__(
        self,
        on_transcript: Callable[[str], None],
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(daemon=True, name="VoiceListener")
        self._on_transcript = on_transcript
        self._status = status_callback or (lambda _: None)
        self._stop_event = threading.Event()
        self._force_trigger = False

    def trigger_voice(self) -> None:
        """Force the listener to trigger voice capture immediately."""
        self._force_trigger = True

    # ── Public control ────────────────────────────────────────────────────────

    def stop(self) -> None:
        """Signal the listener to exit cleanly."""
        self._stop_event.set()

    # ── Main loop ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        # ── Import optional dependencies ──────────────────────────────────────
        try:
            import sounddevice as sd
        except ImportError:
            logger.error(
                "[voice] sounddevice not installed. Run: pip install sounddevice"
            )
            return

        try:
            from openwakeword.model import Model as OWWModel
        except ImportError:
            logger.error(
                "[voice] openwakeword not installed. Run: pip install openwakeword"
            )
            return

        try:
            from faster_whisper import WhisperModel
        except ImportError:
            logger.error(
                "[voice] faster-whisper not installed. Run: pip install faster-whisper"
            )
            return

        # ── Load openwakeword model ───────────────────────────────────────────
        try:
            logger.info("[voice] Loading wake word model '%s'…", _WAKE_WORD)
            oww = OWWModel(
                wakeword_models=[_WAKE_WORD],
                inference_framework="onnx",
            )
            logger.info("[voice] Wake word model loaded — say '%s' to activate", _WAKE_WORD)
        except Exception as exc:
            logger.error("[voice] openwakeword init failed: %s", exc)
            logger.error(
                "[voice] Available models: hey_jarvis, alexa, hey_mycroft, "
                "hey_rhasspy — set WAKE_WORD in .env"
            )
            return

        # ── Load Whisper model ────────────────────────────────────────────────
        try:
            whisper = WhisperModel(_WHISPER_MODEL, device="cpu", compute_type="int8")
            logger.info("[voice] Whisper model '%s' loaded", _WHISPER_MODEL)
        except Exception as exc:
            logger.error("[voice] faster-whisper init failed: %s", exc)
            return

        # ── Audio stream via sounddevice ──────────────────────────────────────
        # We use a blocking queue so the run() thread consumes frames cleanly.
        import queue as _queue
        audio_q: _queue.Queue[np.ndarray] = _queue.Queue()

        def _audio_callback(indata: np.ndarray, frames: int, time_info, status):
            if status:
                logger.debug("[voice] sounddevice status: %s", status)
            # indata shape: (frames, channels) — flatten to mono int16
            mono = indata[:, 0].copy()
            audio_q.put(mono)

        try:
            stream = sd.InputStream(
                samplerate=_SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=_CHUNK_FRAMES,
                callback=_audio_callback,
            )
            stream.start()
            logger.info("[voice] Audio stream started at %d Hz", _SAMPLE_RATE)
        except Exception as exc:
            logger.error("[voice] Failed to open microphone: %s", exc)
            return

        self._status(f"Listening for '{_WAKE_WORD.replace('_', ' ').title()}'…")
        logger.info("[voice] Listening for wake word '%s'…", _WAKE_WORD)

        try:
            while not self._stop_event.is_set():
                # Get next audio chunk
                try:
                    chunk_f32 = audio_q.get(timeout=1.0)
                except _queue.Empty:
                    continue

                # Convert float32 → int16 for openwakeword
                chunk_i16 = (chunk_f32 * 32767).astype(np.int16)

                # Feed to openwakeword
                predictions = oww.predict(chunk_i16)

                # Check if any configured wake word exceeded threshold
                triggered = self._force_trigger or (
                    any(
                        score >= _OWW_THRESHOLD
                        for score in predictions.get(_WAKE_WORD, {}).values()
                        if isinstance(score, float)
                    ) if isinstance(predictions.get(_WAKE_WORD), dict) else (
                        predictions.get(_WAKE_WORD, 0.0) >= _OWW_THRESHOLD
                    )
                )

                if triggered:
                    self._force_trigger = False
                    logger.info("[voice] Wake word detected!")
                    try:
                        show_balloon_notification("Jarvis", "Listening for your command...")
                    except Exception:
                        pass
                    try:
                        from utils.tts import stop_speech
                        stop_speech()
                    except Exception as e:
                        logger.debug("[voice] Error interrupting speech: %s", e)

                    self._status("Recording… (speak your command)")

                    # Drain the queue so we start fresh recording
                    while not audio_q.empty():
                        try:
                            audio_q.get_nowait()
                        except _queue.Empty:
                            break

                    # Record command until silence
                    audio_data = self._record_command(audio_q)
                    oww.reset()  # reset OWW state after trigger

                    if audio_data is not None and len(audio_data) > 0:
                        self._status("Transcribing…")
                        transcript = self._transcribe(whisper, audio_data)
                        if transcript:
                            logger.info("[voice] Transcript: %r", transcript)
                            self._status(f'Heard: "{transcript}"')
                            try:
                                self._on_transcript(transcript)
                            except Exception as exc:
                                logger.error("[voice] Callback error: %s", exc)

                    self._status(
                        f"Listening for '{_WAKE_WORD.replace('_', ' ').title()}'…"
                    )

        finally:
            stream.stop()
            stream.close()
            logger.info("[voice] Listener shut down cleanly.")

    # ── Recording ─────────────────────────────────────────────────────────────

    def _record_command(self, audio_q) -> np.ndarray | None:
        """
        Record audio from the queue until SILENCE_SEC of silence or
        RECORD_MAX_SEC elapsed. Returns int16 PCM array or None.
        """
        import queue as _queue

        frames: list[np.ndarray] = []
        silence_chunks = 0
        max_chunks = int(_RECORD_MAX_SEC * _SAMPLE_RATE / _CHUNK_FRAMES)
        silence_limit = int(_SILENCE_SEC * _SAMPLE_RATE / _CHUNK_FRAMES)

        for _ in range(max_chunks):
            if self._stop_event.is_set():
                break
            try:
                chunk_f32 = audio_q.get(timeout=1.5)
            except _queue.Empty:
                break

            chunk_i16 = (chunk_f32 * 32767).astype(np.int16)
            frames.append(chunk_i16)

            rms = float(np.sqrt(np.mean(chunk_i16.astype(np.float32) ** 2)))
            if rms < _ENERGY_THRESH:
                silence_chunks += 1
                if silence_chunks >= silence_limit:
                    break
            else:
                silence_chunks = 0

        if not frames:
            return None
        return np.concatenate(frames)

    # ── Transcription ─────────────────────────────────────────────────────────

    def _transcribe(self, whisper, pcm_i16: np.ndarray) -> str:
        """Write PCM int16 to a temp WAV and run faster-whisper on it."""
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                tmp_path = f.name

            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)        # 16-bit
                wf.setframerate(_SAMPLE_RATE)
                wf.writeframes(pcm_i16.tobytes())

            segments, _ = whisper.transcribe(tmp_path)
            text = " ".join(seg.text for seg in segments).strip()

            try:
                os.unlink(tmp_path)
            except OSError:
                pass

            return text

        except Exception as exc:
            logger.error("[voice] Transcription failed: %s", exc)
            return ""


def show_balloon_notification(title: str, text: str) -> None:
    """Display a Windows balloon system tray notification."""
    import subprocess
    import os
    if os.name != "nt":
        return
    ps_cmd = (
        f"[void] [System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); "
        f"$notification = New-Object System.Windows.Forms.NotifyIcon; "
        f"$notification.Icon = [System.Drawing.SystemIcons]::Information; "
        f"$notification.BalloonTipTitle = '{title}'; "
        f"$notification.BalloonTipText = '{text}'; "
        f"$notification.Visible = $true; "
        f"$notification.ShowBalloonTip(3000)"
    )
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
    except Exception:
        pass
