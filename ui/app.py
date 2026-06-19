"""
ui/app.py
─────────
NiceGUI-based chat dashboard for Nova.

Layout:
  ┌─────────────────────────────────────────────┐
  │  🤖 Nova          [status pill]  [settings]  │  ← nav bar
  ├──────────────┬──────────────────────────────┤
  │  History     │   Chat area                  │
  │  sidebar     │   (bubbles)                  │
  │  (recent     │                              │
  │   commands)  │   [input bar] [Send] [🎤]    │
  └──────────────┴──────────────────────────────┘

All processing happens via core.router.process_input() which saves
every exchange to SQLite and routes through the LangGraph agent.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from typing import Any

from dotenv import load_dotenv
from nicegui import app as _app
from nicegui import ui

load_dotenv()
logger = logging.getLogger(__name__)

# ── Shared state (set by main.py before ui.run()) ────────────────────────────
_agent: Any = None        # compiled LangGraph agent
_thread_id: str = "default"

# ── Sequential message queue ──────────────────────────────────────────────────
_message_queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
_worker_task: asyncio.Task | None = None

# UI element references (populated at build time)
_chat_container = None
_status_label = None
_status_dot = None
_history_container = None
_input_field = None
_char_count_label = None

_AGENT_NAME = os.getenv("AGENT_NAME", "Nova")
_STATUS_IDLE = f"{_AGENT_NAME} is ready"
_STATUS_THINKING = "Thinking…"
_STATUS_RECORDING = "Recording…"
_STATUS_TRANSCRIBING = "Transcribing…"


# ── Custom CSS ────────────────────────────────────────────────────────────────
_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:ital,opsz,wght@0,14..32,100..900;1,14..32,100..900&family=JetBrains+Mono:wght@400;500&display=swap');

/* ── Tokens ── */
:root {
  --bg:          #080c14;
  --bg2:         #0c1220;
  --surface:     #111827;
  --surface2:    #1a2236;
  --surface3:    #202d42;
  --border:      rgba(255,255,255,.07);
  --border2:     rgba(255,255,255,.12);
  --accent:      #5b6ef5;
  --accent-soft: rgba(91,110,245,.12);
  --accent-glow: rgba(91,110,245,.25);
  --purple:      #8b5cf6;
  --emerald:     #10b981;
  --red:         #ef4444;
  --amber:       #f59e0b;
  --t1:          #f0f4ff;
  --t2:          #8b9cc8;
  --t3:          #4b5a7a;
  --radius-lg:   16px;
  --radius-md:   10px;
  --radius-sm:   7px;
  --sidebar-w:   268px;
  --nav-h:       58px;
  --shadow-sm:   0 1px 3px rgba(0,0,0,.4);
  --shadow-md:   0 4px 20px rgba(0,0,0,.5);
  --shadow-glow: 0 0 30px rgba(91,110,245,.15);
}

/* ── Reset & base ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html, body { height: 100%; overflow: hidden; }
body {
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
  background: var(--bg);
  color: var(--t1);
  -webkit-font-smoothing: antialiased;
}

/* ── Grain texture overlay ── */
body::before {
  content: '';
  position: fixed; inset: 0; pointer-events: none; z-index: 0;
  opacity: .028;
  background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='noise'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23noise)'/%3E%3C/svg%3E");
  background-size: 128px;
}

/* ── Gradient mesh background ── */
body::after {
  content: '';
  position: fixed; inset: 0; pointer-events: none; z-index: 0;
  background:
    radial-gradient(ellipse 70% 50% at 15% 20%, rgba(91,110,245,.07) 0%, transparent 60%),
    radial-gradient(ellipse 50% 60% at 85% 80%, rgba(139,92,246,.05) 0%, transparent 60%);
}

/* ── Scrollbars ── */
::-webkit-scrollbar { width: 3px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--surface3); border-radius: 99px; }
::-webkit-scrollbar-thumb:hover { background: var(--t3); }

/* ═══════════════════════════════════════════════
   NAV BAR
═══════════════════════════════════════════════ */
.nova-nav {
  position: fixed; top: 0; left: 0; right: 0; z-index: 200;
  height: var(--nav-h);
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 1.25rem 0 1rem;
  background: rgba(8,12,20,.85);
  backdrop-filter: blur(24px) saturate(160%);
  border-bottom: 1px solid var(--border);
}

/* Logo mark */
.nova-mark {
  position: relative;
  width: 34px; height: 34px; flex-shrink: 0;
  border-radius: 9px;
  background: linear-gradient(135deg, var(--accent) 0%, var(--purple) 100%);
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 0 0 1px rgba(255,255,255,.1) inset, var(--shadow-glow);
}
.nova-mark svg { width: 18px; height: 18px; }

/* Brand text */
.nova-brand-name {
  font-size: .95rem; font-weight: 700; letter-spacing: -.02em;
  color: var(--t1);
}
.nova-brand-sub {
  font-size: .68rem; color: var(--t3); letter-spacing: .01em; margin-top: 1px;
}

/* Status badge */
.status-badge {
  display: inline-flex; align-items: center; gap: 7px;
  background: var(--surface2);
  border: 1px solid var(--border2);
  border-radius: 99px;
  padding: 5px 13px 5px 9px;
  font-size: .73rem; color: var(--t2);
  transition: all .3s ease;
  box-shadow: var(--shadow-sm);
}
.status-dot {
  width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0;
  background: var(--emerald);
  box-shadow: 0 0 6px var(--emerald);
  transition: background .3s, box-shadow .3s;
}
.status-dot.thinking {
  background: var(--accent);
  box-shadow: 0 0 6px var(--accent);
  animation: pulse-dot 1.2s ease-in-out infinite;
}
@keyframes pulse-dot {
  0%, 100% { opacity: 1; transform: scale(1); }
  50%       { opacity: .5; transform: scale(.8); }
}

/* ═══════════════════════════════════════════════
   LAYOUT SHELL
═══════════════════════════════════════════════ */
.nova-shell {
  position: fixed;
  top: var(--nav-h); left: 0; right: 0; bottom: 0;
  display: flex; overflow: hidden;
  z-index: 1;
}

/* ═══════════════════════════════════════════════
   SIDEBAR
═══════════════════════════════════════════════ */
.nova-sidebar {
  width: var(--sidebar-w); flex-shrink: 0;
  background: var(--bg2);
  border-right: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden;
}

.sidebar-section-label {
  padding: .9rem 1rem .5rem;
  font-size: .64rem; font-weight: 700;
  text-transform: uppercase; letter-spacing: .1em;
  color: var(--t3);
}

.sidebar-divider {
  height: 1px; background: var(--border);
  margin: 0 1rem .5rem;
}

.history-scroll { flex: 1; overflow-y: auto; padding: .25rem .5rem .5rem; }

.history-item {
  display: flex; flex-direction: column; gap: 2px;
  padding: .55rem .75rem;
  border-radius: var(--radius-sm);
  cursor: default;
  transition: background .12s, color .12s;
  position: relative;
  overflow: hidden;
}
.history-item::before {
  content: '';
  position: absolute; left: 0; top: 20%; bottom: 20%;
  width: 2.5px; border-radius: 0 2px 2px 0;
  background: transparent; transition: background .15s;
}
.history-item:hover { background: var(--surface2); }
.history-item:hover::before { background: var(--t3); }
.history-item.intent-research::before { background: #3b82f6; }
.history-item.intent-system::before   { background: var(--amber); }
.history-item.intent-chat::before     { background: var(--accent); }

.history-ts {
  font-size: .61rem; color: var(--t3);
  font-variant-numeric: tabular-nums;
}
.history-text {
  font-size: .76rem; color: var(--t2);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.history-item:hover .history-text { color: var(--t1); }

/* ═══════════════════════════════════════════════
   CHAT PANEL
═══════════════════════════════════════════════ */
.nova-chat-panel {
  flex: 1; display: flex; flex-direction: column; overflow: hidden;
  position: relative;
}

.chat-scroll-area {
  flex: 1; overflow-y: auto;
  padding: 1.75rem 1.5rem 1rem;
  scroll-behavior: smooth;
}

/* ── Message rows ── */
.msg-row {
  display: flex; gap: .75rem; align-items: flex-end;
  animation: slideUp .22s cubic-bezier(.16,1,.3,1) both;
}
@keyframes slideUp {
  from { opacity: 0; transform: translateY(10px); }
  to   { opacity: 1; transform: translateY(0); }
}

.msg-row + .msg-row { margin-top: 1rem; }
.msg-row.user { flex-direction: row-reverse; }
.msg-row.nova { flex-direction: row; }

/* ── Avatars ── */
.msg-avatar {
  width: 30px; height: 30px; border-radius: 50%;
  flex-shrink: 0; display: flex; align-items: center; justify-content: center;
  font-size: .85rem; position: relative;
}
.avatar-nova {
  background: linear-gradient(135deg, var(--accent), var(--purple));
  box-shadow: 0 0 0 2px rgba(91,110,245,.25), 0 0 14px rgba(91,110,245,.2);
}
.avatar-user {
  background: var(--surface3);
  border: 1px solid var(--border2);
}
.avatar-nova svg, .avatar-user svg {
  width: 15px; height: 15px;
}

/* ── Bubbles ── */
.msg-content { display: flex; flex-direction: column; gap: 3px; max-width: 70%; }
.msg-row.user .msg-content { align-items: flex-end; }

.msg-bubble {
  padding: .7rem 1rem;
  border-radius: var(--radius-lg);
  font-size: .865rem; line-height: 1.65;
  position: relative;
}
.bubble-nova {
  background: var(--surface2);
  border: 1px solid var(--border);
  border-bottom-left-radius: 4px;
  color: var(--t1);
}
.bubble-user {
  background: linear-gradient(145deg, var(--accent) 0%, var(--purple) 100%);
  border-bottom-right-radius: 4px;
  color: #fff;
  box-shadow: 0 2px 12px rgba(91,110,245,.3);
}

/* Markdown inside bubbles */
.msg-bubble p { margin: 0 0 .5em; }
.msg-bubble p:last-child { margin-bottom: 0; }
.msg-bubble code {
  background: rgba(255,255,255,.08); border-radius: 4px;
  padding: 1px 5px; font-family: 'JetBrains Mono', monospace;
  font-size: .8em;
}
.msg-bubble pre {
  background: rgba(0,0,0,.35); border-radius: var(--radius-sm);
  padding: .75rem 1rem; margin: .5rem 0;
  overflow-x: auto; border: 1px solid var(--border);
}
.msg-bubble pre code { background: none; padding: 0; }
.msg-bubble ul, .msg-bubble ol { padding-left: 1.25rem; }
.msg-bubble li { margin-bottom: .25rem; }
.msg-bubble a { color: #93a8ff; text-decoration: underline; }

.msg-meta {
  font-size: .63rem; color: var(--t3);
  display: flex; align-items: center; gap: 5px;
  padding: 0 2px;
  font-variant-numeric: tabular-nums;
}

/* ── Tags ── */
.intent-chip {
  font-size: .59rem; font-weight: 700; text-transform: uppercase;
  letter-spacing: .06em; padding: 2px 6px; border-radius: 4px;
}
.intent-research { background: rgba(59,130,246,.12); color: #7ab3ff; }
.intent-system   { background: rgba(245,158,11,.12); color: #fbbf24; }
.intent-chat     { background: rgba(91,110,245,.12);  color: #8b9cf6; }

.src-badge {
  font-size: .59rem; font-weight: 600; letter-spacing: .04em;
  text-transform: uppercase; padding: 2px 5px; border-radius: 4px;
}
.src-voice { background: rgba(245,158,11,.12); color: #fbbf24; }

/* ── Typing indicator ── */
.typing-bubble {
  display: flex; align-items: center; gap: 4px; padding: .7rem 1rem;
}
.typing-dot {
  width: 5px; height: 5px; border-radius: 50%;
  background: var(--t3);
  animation: typingBounce 1.1s ease-in-out infinite;
}
.typing-dot:nth-child(2) { animation-delay: .18s; }
.typing-dot:nth-child(3) { animation-delay: .36s; }
@keyframes typingBounce {
  0%, 60%, 100% { transform: translateY(0);   opacity: .5; }
  30%            { transform: translateY(-5px); opacity: 1; }
}

/* ── Empty state ── */
.chat-empty {
  flex: 1; display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  padding: 2rem; text-align: center; gap: .75rem;
  min-height: 300px;
}
.empty-orb {
  width: 72px; height: 72px; border-radius: 50%;
  background: linear-gradient(135deg, var(--accent) 0%, var(--purple) 100%);
  display: flex; align-items: center; justify-content: center;
  margin-bottom: .5rem;
  box-shadow: 0 0 0 12px rgba(91,110,245,.07), 0 0 40px rgba(91,110,245,.15);
}
.empty-orb svg { width: 30px; height: 30px; }
.empty-title {
  font-size: 1.05rem; font-weight: 700; color: var(--t1);
  letter-spacing: -.02em;
}
.empty-sub { font-size: .82rem; color: var(--t3); max-width: 300px; line-height: 1.6; }
.empty-hint {
  display: inline-flex; align-items: center; gap: 6px;
  margin-top: .5rem;
  background: var(--surface2); border: 1px solid var(--border);
  border-radius: 99px; padding: 5px 14px;
  font-size: .72rem; color: var(--t2);
}
kbd {
  background: var(--surface3); border: 1px solid var(--border2);
  border-radius: 4px; padding: 1px 5px; font-size: .65rem;
  font-family: 'JetBrains Mono', monospace; color: var(--t2);
}

/* ═══════════════════════════════════════════════
   INPUT BAR
═══════════════════════════════════════════════ */
.input-bar-wrap {
  padding: .875rem 1.25rem 1rem;
  background: linear-gradient(to top, var(--bg) 60%, transparent);
  position: relative;
}
.input-bar {
  display: flex; gap: .625rem; align-items: flex-end;
  background: var(--surface2);
  border: 1px solid var(--border2);
  border-radius: var(--radius-lg);
  padding: .625rem .625rem .625rem .875rem;
  transition: border-color .2s, box-shadow .2s;
  box-shadow: var(--shadow-sm);
}
.input-bar:focus-within {
  border-color: rgba(91,110,245,.45);
  box-shadow: 0 0 0 3px var(--accent-soft), var(--shadow-sm);
}

/* Quasar textarea override */
.nova-textarea .q-field__control { background: transparent !important; }
.nova-textarea .q-field__native { 
  color: var(--t1) !important;
  font-family: 'Inter', sans-serif !important;
  font-size: .875rem !important;
  line-height: 1.55 !important;
  resize: none !important;
  min-height: 24px !important;
  max-height: 160px !important;
}
.nova-textarea .q-field__bottom { display: none !important; }
.nova-textarea .q-field__control::before,
.nova-textarea .q-field__control::after { display: none !important; }
.nova-textarea { flex: 1; }

.input-actions { display: flex; align-items: flex-end; gap: .375rem; }

.send-btn {
  background: linear-gradient(135deg, var(--accent), var(--purple)) !important;
  border: none !important; border-radius: var(--radius-sm) !important;
  color: #fff !important; font-size: .82rem !important; font-weight: 600 !important;
  padding: .5rem 1.1rem !important; height: 36px !important;
  transition: opacity .15s, transform .15s, box-shadow .15s !important;
  white-space: nowrap;
  box-shadow: 0 2px 8px rgba(91,110,245,.3) !important;
  letter-spacing: .01em !important;
}
.send-btn:hover { opacity: .9; transform: translateY(-1px); box-shadow: 0 4px 14px rgba(91,110,245,.4) !important; }
.send-btn:active { transform: scale(.97); }

.mic-btn {
  background: var(--surface3) !important;
  border: 1px solid var(--border2) !important;
  color: var(--t3) !important;
  border-radius: var(--radius-sm) !important;
  width: 36px !important; height: 36px !important;
  font-size: 1rem !important;
  transition: all .15s !important;
  display: flex !important; align-items: center !important; justify-content: center !important;
}
.mic-btn:hover { border-color: var(--accent) !important; color: var(--accent) !important; background: var(--accent-soft) !important; }

.input-footer {
  display: flex; justify-content: space-between; align-items: center;
  padding: .35rem .25rem 0;
}
.input-hint { font-size: .66rem; color: var(--t3); }
.char-count  { font-size: .66rem; color: var(--t3); font-variant-numeric: tabular-nums; }

/* ── NiceGUI & Quasar global overrides ── */
.nicegui-content { padding: 0 !important; }
.q-page { min-height: unset !important; }
.q-scrollarea__content { display: flex; flex-direction: column; }
"""

# ── SVG icons ─────────────────────────────────────────────────────────────────
_ICON_NOVA = """<svg viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
  <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>
</svg>"""

_ICON_USER = """<svg viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.6)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
  <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/>
  <circle cx="12" cy="7" r="4"/>
</svg>"""

_ICON_SEND = """<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14">
  <line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>
</svg>"""

_ICON_EMPTY = """<svg viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
  <circle cx="12" cy="12" r="10"/>
  <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/>
  <line x1="12" y1="17" x2="12.01" y2="17"/>
</svg>"""


# ── Build the page ────────────────────────────────────────────────────────────

def set_agent(agent: Any) -> None:
    """Set the compiled LangGraph agent dynamically."""
    global _agent
    _agent = agent


def _start_worker() -> None:
    """Start the sequential message queue worker task."""
    global _worker_task
    if _worker_task is None or _worker_task.done():
        from nicegui import background_tasks
        _worker_task = background_tasks.create(_queue_worker())


def setup_ui(agent: Any = None) -> None:
    """
    Build the NiceGUI page. Call this BEFORE ui.run().

    Args:
        agent: The compiled LangGraph agent from core.agent_engine.build_agent().
    """
    global _agent, _chat_container, _status_label, _status_dot, \
           _history_container, _input_field, _char_count_label
    if agent is not None:
        _agent = agent

    ui.add_head_html(f"<style>{_CSS}</style>")
    ui.add_head_html(f"""
        <title>{_AGENT_NAME} — Personal AI</title>
        <meta name="description" content="{_AGENT_NAME} — your personal AI assistant">
        <meta name="viewport" content="width=device-width, initial-scale=1">
    """)

    # ── Navigation bar ────────────────────────────────────────────────────────
    with ui.element("nav").classes("nova-nav"):
        # Left: brand
        with ui.element("div").style("display:flex;align-items:center;gap:10px"):
            with ui.element("div").classes("nova-mark"):
                ui.html(_ICON_NOVA)
            with ui.element("div").style("display:flex;flex-direction:column;gap:1px"):
                ui.element("div").classes("nova-brand-name").style("display:block").bind_text_from(
                    _app, "storage"
                ) if False else ui.html(f'<span class="nova-brand-name">{_AGENT_NAME}</span>')
                ui.html('<span class="nova-brand-sub">Personal AI Assistant</span>')

        # Right: status badge
        with ui.element("div").classes("status-badge"):
            _status_dot = ui.element("div").classes("status-dot")
            _status_label = ui.label(_STATUS_IDLE).style(
                "font-size:.73rem;color:var(--t2);letter-spacing:.01em"
            )

    # ── Body shell ────────────────────────────────────────────────────────────
    with ui.element("div").classes("nova-shell"):

        # ── Sidebar ───────────────────────────────────────────────────────────
        with ui.element("aside").classes("nova-sidebar"):
            ui.html('<div class="sidebar-section-label">Conversation History</div>')
            ui.html('<div class="sidebar-divider"></div>')
            with ui.scroll_area().classes("history-scroll"):
                _history_container = ui.column().classes("w-full").style("gap:1px")

        # ── Chat panel ────────────────────────────────────────────────────────
        with ui.element("div").classes("nova-chat-panel"):
            with ui.scroll_area().classes("chat-scroll-area"):
                _chat_container = ui.column().classes("w-full").style("gap:0")

                # Empty state
                with _chat_container:
                    with ui.element("div").classes("chat-empty"):
                        with ui.element("div").classes("empty-orb"):
                            ui.html(_ICON_EMPTY)
                        ui.html(f'<div class="empty-title">How can I help you today?</div>')
                        ui.html(
                            f'<div class="empty-sub">'
                            f"I'm {_AGENT_NAME}, your personal AI. Ask me anything — "
                            f"I can search the web, control your system, or just chat."
                            f"</div>"
                        )
                        ui.html(
                            '<div class="empty-hint">'
                            'Press <kbd>Ctrl</kbd> + <kbd>Enter</kbd> to send'
                            "</div>"
                        )

            # ── Input bar ─────────────────────────────────────────────────────
            with ui.element("div").classes("input-bar-wrap"):
                with ui.element("div").classes("input-bar"):
                    _input_field = (
                        ui.textarea(placeholder=f"Message {_AGENT_NAME}…")
                        .classes("nova-textarea")
                        .props("rows=1 autogrow borderless")
                        .on("keyup", _on_keyup)
                    )
                    with ui.element("div").classes("input-actions"):
                        ui.button("🎤", on_click=_on_mic_click).classes("mic-btn")
                        ui.button("Send", on_click=_on_send).classes("send-btn")

                with ui.element("div").classes("input-footer"):
                    ui.html('<span class="input-hint"><kbd>Ctrl</kbd>+<kbd>Enter</kbd> to send</span>')
                    _char_count_label = ui.html('<span class="char-count"></span>')

        # Keyboard shortcut: Ctrl+Enter sends
        ui.keyboard(on_key=_on_key)

    # Load history sidebar on startup
    _refresh_history()

    # Start sequential message queue worker when NiceGUI starts
    _app.on_startup(_start_worker)


# ── Event handlers ────────────────────────────────────────────────────────────

def _on_key(e) -> None:
    """Send on Ctrl+Enter."""
    if e.key == "Enter" and e.modifiers.ctrl:
        from nicegui import background_tasks
        background_tasks.create(_on_send())


def _on_keyup(e) -> None:
    """Update character count on keyup."""
    global _char_count_label, _input_field
    if _char_count_label and _input_field:
        n = len(_input_field.value or "")
        _char_count_label.content = f'<span class="char-count">{n if n else ""}</span>'


async def _on_send() -> None:
    """Handle the Send button click — async so NiceGUI awaits it properly."""
    global _input_field
    text = (_input_field.value or "").strip()
    if not text:
        return
    _input_field.value = ""
    if _char_count_label:
        _char_count_label.content = '<span class="char-count"></span>'
    await _process_and_render(text, source="chat")


def _on_mic_click() -> None:
    """Placeholder for manual voice trigger (real wake word runs in background)."""
    ui.notify(
        f"Voice listener runs in the background. Just say '{_AGENT_NAME}' to activate!",
        type="info",
        position="top-right",
        close_button=True,
    )


async def _queue_worker() -> None:
    """Worker task that processes user commands sequentially from the queue."""
    while True:
        try:
            text, source = await _message_queue.get()
            await _process_and_render_impl(text, source)
            _message_queue.task_done()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("[ui] Queue worker error: %s", exc)
            await asyncio.sleep(1)


async def _process_and_render(text: str, source: str = "chat") -> None:
    """
    Renders user bubble immediately and queues it for sequential processing.
    """
    # 1. Show user bubble immediately
    _add_message_bubble(text, role="user", source=source)
    # 2. Put in FIFO queue
    await _message_queue.put((text, source))


async def _process_and_render_impl(text: str, source: str = "chat") -> None:
    """
    Send text to the router and update the UI. Run sequentially by the queue worker.
    """
    global _agent

    _set_status(_STATUS_THINKING, thinking=True)

    # Typing indicator
    typing_el = _add_typing_indicator()

    # Run the (blocking) agent in a thread pool
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            _call_router,
            text,
            source,
        )
        typing_el.delete()
        _add_message_bubble(result.response, role="nova", intent=result.intent)
        _set_status(_STATUS_IDLE, thinking=False)
        _refresh_history()

        # Speak the response aloud for voice commands
        if source == "voice":
            from utils.tts import speak
            speak(result.response)

    except Exception as exc:
        typing_el.delete()
        logger.error("[ui] Processing error: %s", exc)
        _add_message_bubble(f"⚠️ {exc}", role="nova")
        _set_status(_STATUS_IDLE, thinking=False)


def _call_router(text: str, source: str):
    """Synchronous wrapper for core.router.process_input (called from thread pool)."""
    from core.router import process_input
    return process_input(text, source=source, agent=_agent, thread_id=_thread_id)


# ── UI helpers ────────────────────────────────────────────────────────────────

def _add_message_bubble(
    text: str,
    role: str = "nova",
    source: str = "chat",
    intent: str | None = None,
) -> None:
    """Append a chat bubble to the message container."""
    ts = time.strftime("%H:%M")
    icon = _ICON_NOVA if role == "nova" else _ICON_USER
    bubble_cls = "bubble-nova" if role == "nova" else "bubble-user"
    avatar_cls = "avatar-nova" if role == "nova" else "avatar-user"
    row_cls = f"msg-row {role}"

    # Build meta line
    meta_parts = [f'<span>{ts}</span>']
    if intent and intent != "chat":
        meta_parts.insert(0, f'<span class="intent-chip intent-{intent}">{intent}</span>')
    if source == "voice":
        meta_parts.append(f'<span class="src-badge src-voice">voice</span>')
    meta_html = "".join(meta_parts)

    with _chat_container:
        with ui.element("div").classes(row_cls):
            with ui.element("div").classes(f"msg-avatar {avatar_cls}"):
                ui.html(icon)
            with ui.element("div").classes("msg-content"):
                with ui.element("div").classes(f"msg-bubble {bubble_cls}"):
                    ui.markdown(text)
                with ui.element("div").classes("msg-meta"):
                    ui.html(meta_html)


def _add_typing_indicator():
    """Show animated typing dots while the agent is working."""
    with _chat_container:
        with ui.element("div").classes("msg-row nova") as el:
            with ui.element("div").classes("msg-avatar avatar-nova"):
                ui.html(_ICON_NOVA)
            with ui.element("div").classes("msg-bubble bubble-nova"):
                with ui.element("div").classes("typing-bubble"):
                    ui.html(
                        '<div class="typing-dot"></div>'
                        '<div class="typing-dot"></div>'
                        '<div class="typing-dot"></div>'
                    )
    return el


def _set_status(text: str, thinking: bool = False) -> None:
    """Update the nav status badge."""
    if _status_label:
        _status_label.text = text
    if _status_dot:
        if thinking:
            _status_dot.classes(add="thinking")
        else:
            _status_dot.classes(remove="thinking")


def _refresh_history() -> None:
    """Reload the history sidebar from SQLite."""
    from core.memory import get_history

    if _history_container is None:
        return

    _history_container.clear()
    rows = get_history(limit=40)

    with _history_container:
        if not rows:
            ui.html(
                '<div style="padding:.75rem 1rem;font-size:.74rem;color:var(--t3)">'
                "No history yet. Start a conversation!"
                "</div>"
            )
            return

        for row in rows:
            ts_raw = row.get("ts", "")[:16].replace("T", " ")
            text = row.get("text", "")[:55]
            intent = row.get("intent") or "chat"
            cls = f"history-item intent-{intent}"

            with ui.element("div").classes(cls):
                ui.html(f'<div class="history-ts">{ts_raw}</div>')
                ui.html(f'<div class="history-text">{text}</div>')


# ── Voice status bridge ───────────────────────────────────────────────────────

def set_voice_status(text: str) -> None:
    """Called by the VoiceListener thread to update the status pill."""
    _set_status(text, thinking="Recording" in text or "Transcribing" in text)


def voice_transcript_received(transcript: str) -> None:
    """
    Called by the VoiceListener thread when a command is transcribed.
    Schedules UI update on the NiceGUI event loop safely.
    """
    from nicegui import background_tasks
    background_tasks.create(_process_and_render(transcript, source="voice"))
