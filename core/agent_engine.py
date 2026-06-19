"""
core/agent_engine.py
────────────────────
LangGraph ReAct agent powered by Google Gemini.

- Uses SqliteSaver for cross-session memory (conversation threads persist).
- Tools are injected at build time; add new tools in tools/ and register below.
- Each session is identified by a thread_id (defaults to "default").

Usage:
  from core.agent_engine import build_agent, run_agent
  agent = build_agent()
  reply = run_agent(agent, "What is the capital of France?", thread_id="session-1")
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.prebuilt import create_react_agent

load_dotenv()

# ── Paths ─────────────────────────────────────────────────────────────────────
_DB_PATH = str(Path(__file__).parent.parent / "data" / "history.db")

# ── Agent system prompt ───────────────────────────────────────────────────────
_SYSTEM_PROMPT = """You are Jarvis, a highly capable personal AI assistant running locally on the user's machine.

Your personality:
- Concise, precise, and proactive — you don't pad responses.
- Friendly but professional, like a brilliant colleague.
- When unsure, you say so clearly rather than hallucinating.

Your capabilities (via tools):
- web_search: Search the internet for up-to-date information.
- list_files: List files and folders on the local machine.
- open_app: Launch a local application by name.
- search_memory: Search the user's past commands and conversations.

Always think step-by-step before calling a tool. If you can answer from your knowledge, do so directly.
When the user gives a voice command, be especially concise — your response will be spoken aloud.
"""


def build_agent(thread_id: str = "default") -> Any:
    """
    Build and return a compiled LangGraph ReAct agent.

    The agent is backed by SqliteSaver so conversations persist across restarts.
    Call this once at startup and reuse the returned object.
    """
    # Lazy import tools here to avoid circular imports
    from tools.web_search import web_search_tool
    from tools.sys_control import list_files_tool, open_app_tool
    from tools.memory_search import memory_search_tool

    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key or "your_google_api_key_here" in api_key:
        raise ValueError(
            "\n"
            "┌────────────────────────────────────────────────────────────────────────┐\n"
            "│  ⚠️  Gemini API Key Required                                            │\n"
            "├────────────────────────────────────────────────────────────────────────┤\n"
            "│  To run Nova, you must configure a Gemini API key.                     │\n"
            "│                                                                        │\n"
            "│  1. Open the '.env' file in the project directory.                     │\n"
            "│  2. Replace 'your_google_api_key_here' with your actual API key.       │\n"
            "│     (Get a free key from: https://aistudio.google.com/app/apikey)      │\n"
            "└────────────────────────────────────────────────────────────────────────┘"
        )

    llm = ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash"),
        google_api_key=api_key,
        temperature=0.3,
        streaming=False,
    )

    tools = [web_search_tool, list_files_tool, open_app_tool, memory_search_tool]

    # SqliteSaver is used as LangGraph's checkpointer — it persists the full
    # message graph so conversations survive app restarts.
    Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    checkpointer = SqliteSaver(conn)

    agent = create_react_agent(
        llm,
        tools,
        checkpointer=checkpointer,
        prompt=_SYSTEM_PROMPT,
    )
    return agent


def run_agent(agent: Any, text: str, thread_id: str = "default") -> str:
    """
    Send `text` to the agent and return the final text response.

    Each `thread_id` maintains its own independent conversation history.
    """
    config = {"configurable": {"thread_id": thread_id}}
    result = agent.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=config,
    )
    # The last message in the list is the AI's final reply
    messages = result.get("messages", [])
    if messages:
        content = messages[-1].content
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict) and "text" in part:
                    parts.append(part["text"])
                elif hasattr(part, "text"):
                    parts.append(getattr(part, "text"))
                else:
                    parts.append(str(part))
            return "".join(parts)
        return str(content) if content is not None else ""
    return "I'm sorry, I couldn't generate a response."
