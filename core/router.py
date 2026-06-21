"""
core/router.py
──────────────
Central dispatcher — receives text from any source (chat or voice),
classifies the intent using Gemini, saves it to memory, and routes it
to the appropriate handler.

Intent categories:
  "chat"      → general conversation / Q&A (default)
  "research"  → requires web search / retrieval
  "system"    → laptop control (open app, list files, etc.)

Usage:
  from core.router import process_input, RouterResult

  result = process_input("Open Spotify", source="voice", agent=agent)
  print(result.intent, result.response)
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Literal

from dotenv import load_dotenv

from core.memory import save_command, update_response

load_dotenv()
logger = logging.getLogger(__name__)

# ── Local intent classifier (no API call) ─────────────────────────────────────
_RESEARCH_WORDS = re.compile(
    r"\b(search|find|look up|google|news|latest|current|today|weather|"
    r"who is|what is|how to|price|stock|score|result|trending)\b",
    re.IGNORECASE,
)
_SYSTEM_WORDS = re.compile(
    r"\b(open|launch|start|run|close|kill|list files|show files|read file|write file|edit file|"
    r"screenshot|volume|brightness|shutdown|restart|lock|mouse|click|double click|keyboard|type|press key|hotkey)\b",
    re.IGNORECASE,
)


def _classify_intent(text: str) -> str:
    """Classify intent locally using keyword heuristics — zero API calls."""
    if _SYSTEM_WORDS.search(text):
        return "system"
    if _RESEARCH_WORDS.search(text):
        return "research"
    return "chat"

@dataclass
class RouterResult:
    text: str
    source: Literal["chat", "voice"]
    intent: str
    response: str
    row_id: int


def _execute_system_command_offline(text: str) -> str:
    """Execute system control and file operations offline without calling Gemini."""
    import re
    import pyautogui
    from pathlib import Path
    
    # Lazy imports to avoid circular dependencies
    from tools.sys_control import open_app_tool, list_files_tool
    from tools.file_ops import read_file_tool, write_file_tool, find_files_tool
    from tools.os_control import (
        mouse_click_tool,
        mouse_move_tool,
        keyboard_type_tool,
        keyboard_press_key_tool,
    )

    text_lower = text.lower().strip()
    
    # 1. Volume Controls
    if "volume up" in text_lower or "increase volume" in text_lower:
        return keyboard_press_key_tool.invoke({"keys": "volumeup"})
    if "volume down" in text_lower or "decrease volume" in text_lower:
        return keyboard_press_key_tool.invoke({"keys": "volumedown"})
    if "mute" in text_lower:
        return keyboard_press_key_tool.invoke({"keys": "volumemute"})
        
    # 2. Screenshot (Fully offline, no Gemini analysis)
    if "screenshot" in text_lower or "capture screen" in text_lower or "capture the screen" in text_lower:
        try:
            Path("data").mkdir(parents=True, exist_ok=True)
            img_path = "data/screenshot.png"
            screenshot = pyautogui.screenshot()
            screenshot.save(img_path)
            return f"Screenshot saved to '{img_path}' successfully."
        except Exception as e:
            return f"Failed to capture screenshot: {e}"

    # 3. Open Application
    open_match = re.search(r"\b(open|launch|start|run)\s+([a-zA-Z0-9_\-\s]+)", text_lower)
    if open_match:
        app_name = open_match.group(2).strip()
        if app_name not in ("file", "files", "folder", "folders", "screenshot"):
            return open_app_tool.invoke({"app_name": app_name})
            
    # 4. Type / Write Text
    type_match = re.search(r"\b(type|write)\s+(.+)", text, re.IGNORECASE)
    if type_match:
        type_text = type_match.group(2).strip()
        # If it says "write hello to file.txt", skip keyboard typing and let file writer handle it below
        if " to file " not in text_lower and " to " not in text_lower:
            if (type_text.startswith('"') and type_text.endswith('"')) or (type_text.startswith("'") and type_text.endswith("'")):
                type_text = type_text[1:-1]
            return keyboard_type_tool.invoke({"text": type_text, "press_enter": True})

    # 5. Hotkeys / Keyboard Press
    press_match = re.search(r"\b(press key|press|hotkey)\s+([a-zA-Z0-9_\-\+\s]+)", text_lower)
    if press_match:
        keys = press_match.group(2).strip()
        return keyboard_press_key_tool.invoke({"keys": keys})

    # 6. Mouse Clicks (Double/Right/Left)
    if "double click" in text_lower:
        coords = re.findall(r"\b\d+\b", text_lower)
        if len(coords) >= 2:
            return mouse_click_tool.invoke({"x": int(coords[0]), "y": int(coords[1]), "clicks": 2})
        x, y = pyautogui.position()
        return mouse_click_tool.invoke({"x": x, "y": y, "clicks": 2})
        
    if "click" in text_lower:
        coords = re.findall(r"\b\d+\b", text_lower)
        button = "right" if "right" in text_lower else "left"
        if len(coords) >= 2:
            return mouse_click_tool.invoke({"x": int(coords[0]), "y": int(coords[1]), "button": button})
        x, y = pyautogui.position()
        return mouse_click_tool.invoke({"x": x, "y": y, "button": button})
        
    # 7. Mouse Move
    if "mouse to" in text_lower or "move mouse to" in text_lower or "move cursor to" in text_lower:
        coords = re.findall(r"\b\d+\b", text_lower)
        if len(coords) >= 2:
            return mouse_move_tool.invoke({"x": int(coords[0]), "y": int(coords[1])})

    # 8. List Files
    if "list files" in text_lower or "show files" in text_lower:
        path = "."
        words = text_lower.split()
        for i, word in enumerate(words):
            if word in ("in", "at", "directory", "folder") and i + 1 < len(words):
                path = words[i+1].strip("'\".,")
                break
        return list_files_tool.invoke({"path": path})

    # 9. Find Files
    if "find file" in text_lower or "search file" in text_lower:
        pattern = "*.*"
        words = text.split()
        for i, word in enumerate(words):
            if word.lower() in ("file", "files", "pattern", "matching") and i + 1 < len(words):
                pattern = words[i+1].strip("'\".,")
                break
        return find_files_tool.invoke({"search_dir": ".", "pattern": pattern})

    # 10. Read File
    if "read file" in text_lower or "view file" in text_lower:
        file_path = ""
        words = text.split()
        for i, word in enumerate(words):
            if word.lower() in ("file", "read", "view") and i + 1 < len(words):
                file_path = words[i+1].strip("'\".,")
                break
        if file_path:
            return read_file_tool.invoke({"file_path": file_path})
        return "Please specify the file path to read."

    # 11. Write File
    if "write file" in text_lower or "create file" in text_lower or "write" in text_lower:
        file_path = ""
        words = text.split()
        for i, word in enumerate(words):
            if word.lower() in ("file", "to") and i + 1 < len(words):
                possible_path = words[i+1].strip("'\".,")
                if "." in possible_path or "/" in possible_path or "\\" in possible_path:
                    file_path = possible_path
                    break
        if file_path:
            content = text.replace(file_path, "")
            for phrase in ("write file", "create file", "write", "to file", "to"):
                content = re.sub(rf"\b{phrase}\b", "", content, flags=re.IGNORECASE)
            content = content.strip().strip("'\"")
            return write_file_tool.invoke({"file_path": file_path, "content": content})
        
    return f"System command recognized: '{text}', but details could not be parsed offline."


# ── 429-aware agent runner ─────────────────────────────────────────────────────────
def _run_agent_with_retry(agent: Any, text: str, thread_id: str, email: str | None = None, max_retries: int = 0) -> str:
    """Run the agent, automatically retrying on 429 rate-limit errors."""
    from core.agent_engine import run_agent

    for attempt in range(max_retries + 1):
        try:
            return run_agent(agent, text, thread_id=thread_id, email=email)
        except Exception as exc:
            exc_str = str(exc)
            if "429" in exc_str or "RESOURCE_EXHAUSTED" in exc_str.upper() or "RESOURCEEXHAUSTED" in exc_str:
                # Extract suggested retry delay from the error message
                delay_match = re.search(r"""retry(?:Delay)?['"]?\s*[':]+\s*['"]?(\d+)""", exc_str, re.IGNORECASE)
                wait = int(delay_match.group(1)) if delay_match else 30
                wait = min(wait + 2, 60)  # small buffer, cap at 60s
                if attempt < max_retries:
                    logger.warning("[router] 429 rate limit hit — waiting %ds before retry %d/%d",
                                   wait, attempt + 1, max_retries)
                    time.sleep(wait)
                    continue
                # All retries exhausted — return friendly message
                return (
                    f"Please wait about {wait} seconds and try again, "
                    f"or consider upgrading your Gemini API plan."
                )
            raise  # re-raise non-rate-limit errors
    return ""  # unreachable


def process_input(
    text: str,
    *,
    source: Literal["chat", "voice"] = "chat",
    agent: Any,
    thread_id: str = "default",
    email: str | None = None,
) -> RouterResult:
    """
    Full pipeline:
      1. Save the raw input to SQLite history.
      2. Classify its intent.
      3. Run local offline system action OR route to Gemini.
      4. Persist the response back to the same SQLite row.
      5. Return a RouterResult with all metadata.
    """
    # 1. Persist user command immediately
    row_id = save_command(text, session_id=thread_id, source=source)
    logger.info("[router] input=%r source=%s", text[:80], source)

    # 2. Classify intent locally (instant, no API call)
    intent = _classify_intent(text)
    logger.info("[router] intent=%s", intent)

    # 3. Run execution (offline system command executor or Gemini LLM agent)
    try:
        if intent == "system":
            logger.info("[router] Executing system command offline...")
            response = _execute_system_command_offline(text)
        else:
            response = _run_agent_with_retry(agent, text, thread_id=thread_id, email=email)
    except Exception as exc:
        logger.error("[router] execution error: %s", exc)
        response = f"Sorry, I ran into an error: {exc}"

    # 4. Update the SQLite row with the response + intent
    update_response(row_id, response, intent=intent)

    return RouterResult(
        text=text,
        source=source,
        intent=intent,
        response=response,
        row_id=row_id,
    )
