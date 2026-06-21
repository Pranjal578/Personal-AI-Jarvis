"""
tools/os_control.py
───────────────────
Advanced local system control: mouse/keyboard simulation, media keys, and screenshot analysis.
"""

from __future__ import annotations

import base64
import logging
import os
from io import BytesIO
from pathlib import Path
from langchain_core.tools import tool
import pyautogui
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI

logger = logging.getLogger(__name__)

# Enable PyAutoGUI failsafe: move mouse to top-left to abort
pyautogui.FAILSAFE = True


@tool
def mouse_click_tool(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """
    Click at specific coordinates on the screen.
    Note: Moving the mouse to the top-left corner triggers a failsafe, aborting execution.

    Args:
        x: Horizontal coordinate (0 to screen width).
        y: Vertical coordinate (0 to screen height).
        button: Mouse button to click ('left', 'right', 'middle'). Defaults to 'left'.
        clicks: Number of clicks. 2 for double click. Defaults to 1.
    """
    try:
        pyautogui.click(x=x, y=y, button=button, clicks=clicks)
        return f"Clicked {button} button {clicks} time(s) at screen coordinates ({x}, {y})."
    except Exception as e:
        return f"Error performing mouse click: {e}"


@tool
def mouse_move_tool(x: int, y: int) -> str:
    """
    Move the mouse cursor to a specific screen coordinate.

    Args:
        x: Horizontal coordinate.
        y: Vertical coordinate.
    """
    try:
        pyautogui.moveTo(x=x, y=y, duration=0.25)
        return f"Moved mouse cursor to coordinates ({x}, {y})."
    except Exception as e:
        return f"Error moving mouse cursor: {e}"


@tool
def get_mouse_position_tool() -> str:
    """
    Get the current mouse cursor position and the screen dimensions.
    Use this to orient yourself and understand screen boundaries.
    """
    try:
        x, y = pyautogui.position()
        width, height = pyautogui.size()
        return f"Current mouse position: ({x}, {y}). Screen Resolution: {width}x{height}."
    except Exception as e:
        return f"Error getting mouse/screen info: {e}"


@tool
def keyboard_type_tool(text: str, press_enter: bool = False) -> str:
    """
    Type text into the currently active text field or window.

    Args:
        text: The string to type.
        press_enter: If True, presses Enter after typing. Defaults to False.
    """
    try:
        pyautogui.write(text, interval=0.01)
        if press_enter:
            pyautogui.press("enter")
        suffix = " and pressed Enter" if press_enter else ""
        return f"Typed text '{text}'{suffix}."
    except Exception as e:
        return f"Error typing text: {e}"


@tool
def keyboard_press_key_tool(keys: str) -> str:
    """
    Press a key or hotkey combination (e.g., 'enter', 'ctrl+c', 'win+d', 'volumeup', 'volumedown', 'volumemute').
    Use this to navigate, trigger Windows shortcuts, or adjust system volume.

    Args:
        keys: Key name or hotkey combination separated by '+' (e.g., 'alt+tab', 'win+r', 'space').
    """
    try:
        parts = [p.strip().lower() for p in keys.split("+")]
        if len(parts) > 1:
            pyautogui.hotkey(*parts)
            return f"Pressed hotkey combination: {' + '.join(parts)}"
        else:
            pyautogui.press(parts[0])
            return f"Pressed key: '{parts[0]}'"
    except Exception as e:
        return f"Error pressing keys: {e}"


@tool
def take_screenshot_tool() -> str:
    """
    Take a screenshot of the user's screen, save it locally, and analyze it using Gemini
    to explain what is currently open and visible on the user's computer.
    """
    try:
        # Ensure data/ directory exists
        Path("data").mkdir(parents=True, exist_ok=True)
        img_path = "data/screenshot.png"

        screenshot = pyautogui.screenshot()
        screenshot.save(img_path)

        # Call Gemini for multimodal description
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

        buffered = BytesIO()
        screenshot.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")

        llm = ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=api_key,
            temperature=0.3,
        )

        msg = HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        "Analyze this screenshot. Describe in detail what is open, "
                        "the visible windows, applications, text, or website content. "
                        "Be structured, concise, and highlight active elements."
                    )
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{img_str}"},
                },
            ]
        )

        res = llm.invoke([msg])
        description = res.content
        return f"Screenshot saved to '{img_path}'.\n\nVisual Analysis of your screen:\n{description}"
    except Exception as e:
        return f"Captured screenshot but analysis failed: {e}"
