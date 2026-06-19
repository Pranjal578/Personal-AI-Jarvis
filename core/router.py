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
    r"\b(open|launch|start|run|close|kill|list files|show files|"
    r"screenshot|volume|brightness|shutdown|restart|lock)\b",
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


# ── 429-aware agent runner ─────────────────────────────────────────────────────────
def _run_agent_with_retry(agent: Any, text: str, thread_id: str, max_retries: int = 0) -> str:
    """Run the agent, automatically retrying on 429 rate-limit errors."""
    from core.agent_engine import run_agent

    for attempt in range(max_retries + 1):
        try:
            return run_agent(agent, text, thread_id=thread_id)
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
                    f"⚠️ Gemini rate limit reached. "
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
) -> RouterResult:
    """
    Full pipeline:
      1. Save the raw input to SQLite history.
      2. Classify its intent.
      3. Run the LangGraph agent (it picks the right tool automatically).
      4. Persist the response back to the same SQLite row.
      5. Return a RouterResult with all metadata.

    The LangGraph agent handles routing to specific tools internally via the
    ReAct loop, so we don't need separate branches here — the intent label
    is stored for analytics / filtering in the history sidebar.
    """
    # 1. Persist user command immediately
    row_id = save_command(text, source=source)
    logger.info("[router] input=%r source=%s", text[:80], source)

    # 2. Classify intent locally (instant, no API call)
    intent = _classify_intent(text)
    logger.info("[router] intent=%s", intent)

    # 3. Run the agent with automatic 429 retry
    try:
        response = _run_agent_with_retry(agent, text, thread_id=thread_id)
    except Exception as exc:
        logger.error("[router] agent error: %s", exc)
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
