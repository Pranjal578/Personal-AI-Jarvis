"""
tools/web_search.py
───────────────────
Tavily-powered web search tool exposed as a LangChain @tool.

The LangGraph agent calls this automatically when it determines
that a web search is needed to answer the user's question.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv
from langchain_core.tools import tool

load_dotenv()


@tool
def web_search_tool(query: str) -> str:
    """
    Search the web for current information about any topic.

    Use this when the user asks about recent events, news, prices,
    weather, or anything that requires up-to-date information beyond
    your training data.

    Args:
        query: A clear, specific search query string.

    Returns:
        A concise summary of the top search results.
    """
    try:
        from tavily import TavilyClient

        api_key = os.getenv("TAVILY_API_KEY")
        if not api_key:
            return "Web search is unavailable: TAVILY_API_KEY not set in .env"

        client = TavilyClient(api_key=api_key)
        results = client.search(
            query=query,
            search_depth="basic",
            max_results=5,
            include_answer=True,
        )

        # Prefer the direct answer if Tavily provides one
        if results.get("answer"):
            return results["answer"]

        # Otherwise, format the top results
        lines = []
        for r in results.get("results", []):
            title = r.get("title", "")
            url = r.get("url", "")
            content = r.get("content", "")
            lines.append(f"**{title}** ({url})\n{content}\n")
        return "\n---\n".join(lines) if lines else "No results found."

    except ImportError:
        return "Tavily not installed. Run: pip install tavily-python"
    except Exception as exc:
        return f"Search failed: {exc}"
