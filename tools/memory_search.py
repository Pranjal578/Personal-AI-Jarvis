"""
tools/memory_search.py
──────────────────────
LangChain tool that lets the agent query the user's own command history
stored in SQLite. Enables queries like:
  "What did I ask about Python last week?"
  "Show me the last 5 commands I gave you."
"""

from __future__ import annotations

from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

from core.memory import search_history, get_history


@tool
def memory_search_tool(query: str, config: RunnableConfig) -> str:
    """
    Search through the user's past commands and Jarvis's responses.

    Use this when the user asks about something they previously discussed,
    wants to recall a past command, or says something like
    'what did I ask about X?' or 'find my last command about Y'.

    Args:
        query: A keyword or phrase to search for in the history.
               Pass an empty string "" to return the 10 most recent entries.

    Returns:
        A formatted list of matching past commands with their responses.
    """
    email = config.get("configurable", {}).get("email")

    if not query or query.strip() == "":
        rows = get_history(limit=10, email=email)
    else:
        rows = search_history(query.strip(), limit=10, email=email)

    if not rows:
        return "No matching commands found in your history."

    lines = ["**Your command history (most recent first):**\n"]
    for row in rows:
        ts = row.get("ts", "")[:19].replace("T", " ")  # trim microseconds
        source = row.get("source", "chat")
        intent = row.get("intent") or "—"
        text = row.get("text", "")
        response = (row.get("response") or "—")[:200]
        lines.append(
            f"🕐 `{ts}` [{source} / {intent}]\n"
            f"   **You:** {text}\n"
            f"   **Jarvis:** {response}\n"
        )

    return "\n".join(lines)
