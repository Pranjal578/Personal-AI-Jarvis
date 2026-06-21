"""
ui/app.py
─────────
NiceGUI-based chat dashboard for Jarvis.

Layout:
  ┌─────────────────────────────────────────────┐
  │  🤖 Jarvis         [status pill]  [settings]  │  ← nav bar
  ├──────────────┬──────────────────────────────┤
  │  History     │   Chat area                  │
  │  sidebar     │   (bubbles)                  │
  │  (grouped    │                              │
  │   sessions)  │   [input bar] [Send] [🎤]    │
  └──────────────┴──────────────────────────────┘
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

from dotenv import load_dotenv
from fastapi.responses import RedirectResponse
from nicegui import app as _app
from nicegui import ui

load_dotenv()
logger = logging.getLogger(__name__)

# ── Desktop Orb FastAPI Endpoint ──────────────────────────────────────────────
@_app.get("/api/orb/action")
async def handle_orb_action(action: str):
    logger.info("Received orb action request: %s", action)
    if action == "click":
        status_text = _status_label.text if _status_label else ""
        text_lower = status_text.lower()
        if "speaking" in text_lower or "thinking" in text_lower or "recording" in text_lower or "transcribing" in text_lower:
            cancel_current_operation()
        else:
            from main import trigger_voice_manually
            trigger_voice_manually()
    elif action == "listen":
        from main import trigger_voice_manually
        trigger_voice_manually()
    elif action == "exit":
        logger.info("Orb requested shutdown. Shutting down host app...")
        _app.shutdown()
    return {"status": "ok"}


# ── Google OAuth Routes ───────────────────────────────────────────────────────
@_app.get("/login/google")
def login_google():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id or client_id.startswith("your_"):
        return RedirectResponse(url="/?oauth_error=credentials_missing")
        
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/oauth2callback")
    state = secrets.token_urlsafe(16)
    _app.storage.user['oauth_state'] = state
    
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "offline",
        "prompt": "select_account"
    }
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)
    return RedirectResponse(url=url)


@_app.get("/oauth2callback")
async def oauth2callback(code: str = None, state: str = None, error: str = None):
    if error:
        return RedirectResponse(url=f"/?oauth_error={error}")
        
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/oauth2callback")
    
    # Verify state to prevent CSRF
    saved_state = _app.storage.user.get('oauth_state')
    if not state or state != saved_state:
        return RedirectResponse(url="/?oauth_error=state_mismatch")
         
    # Exchange authorization code for tokens
    try:
        import json
        token_url = "https://oauth2.googleapis.com/token"
        data = urllib.parse.urlencode({
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"
        }).encode("utf-8")
        
        req = urllib.request.Request(token_url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=5.0) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            
        access_token = res_data.get("access_token")
        if not access_token:
            return RedirectResponse(url="/?oauth_error=invalid_token")
            
        # Get user info
        userinfo_url = f"https://www.googleapis.com/oauth2/v3/userinfo?access_token={access_token}"
        with urllib.request.urlopen(userinfo_url, timeout=5.0) as response:
            user_data = json.loads(response.read().decode("utf-8"))
            
        # Store in user session
        _app.storage.user['authenticated'] = True
        _app.storage.user['email'] = user_data.get("email")
        _app.storage.user['name'] = user_data.get("name")
        _app.storage.user['picture'] = user_data.get("picture")
        logger.info("User %s successfully logged in via Google OAuth", user_data.get('email'))
        
        return RedirectResponse(url="/")
        
    except Exception as e:
        logger.error("OAuth token exchange failed: %s", e)
        return RedirectResponse(url="/?oauth_error=auth_failed")


@_app.get("/logout")
def logout():
    _app.storage.user.clear()
    return RedirectResponse(url="/")

# ── Shared state ─────────────────────────────────────────────────────────────
_agent: Any = None        # compiled LangGraph agent

# Last active email and thread ID (for background tasks/voice commands fallback)
_last_active_email: str | None = None
_last_active_thread_id: str | None = None


def _get_current_user_context() -> tuple[str | None, str | None]:
    """Retrieve the active email and thread ID, falling back to last active if not in client context."""
    try:
        # Check if we are in client context by accessing app.storage.user
        email = _app.storage.user.get('email')
        thread_id = _app.storage.user.get('thread_id')
        return email, thread_id
    except RuntimeError:
        # Active client or request context not found
        return _last_active_email, _last_active_thread_id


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
_empty_state_widget: ui.element | None = None
_voice_orb_container = None
_voice_orb = None
_voice_orb_text = None
_sidebar_el = None

_AGENT_NAME = os.getenv("AGENT_NAME", "Jarvis")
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

.nova-mark {
  position: relative;
  width: 34px; height: 34px; flex-shrink: 0;
  border-radius: 9px;
  background: linear-gradient(135deg, var(--accent) 0%, var(--purple) 100%);
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 0 0 1px rgba(255,255,255,.1) inset, var(--shadow-glow);
}
.nova-mark svg { width: 18px; height: 18px; }

.nova-brand-name {
  font-size: .95rem; font-weight: 700; letter-spacing: -.02em;
  color: var(--t1);
}
.nova-brand-sub {
  font-size: .68rem; color: var(--t3); letter-spacing: .01em; margin-top: 1px;
}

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
  font-size: .64rem; font-weight: 700;
  text-transform: uppercase; letter-spacing: .1em;
  color: var(--t3);
}

.sidebar-divider {
  height: 1px; background: var(--border);
  margin: 0 1rem .5rem;
}

.history-scroll { flex: 1; overflow-y: auto; padding: .25rem .5rem .5rem; }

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

.msg-row {
  display: flex; gap: .75rem; align-items: flex-end;
  width: 100%;
  animation: slideUp .22s cubic-bezier(.16,1,.3,1) both;
}
@keyframes slideUp {
  from { opacity: 0; transform: translateY(10px); }
  to   { opacity: 1; transform: translateY(0); }
}

.msg-row + .msg-row { margin-top: 1rem; }
.msg-row.user { flex-direction: row-reverse; }
.msg-row.nova { flex-direction: row; }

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
.avatar-nova svg, .avatar-user svg { width: 15px; height: 15px; }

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

.nicegui-content { padding: 0 !important; }
.q-page { min-height: unset !important; }
.q-scrollarea__content { display: flex; flex-direction: column; }

/* ── Voice Orb Widget & Talking Effects ── */
.voice-orb-container {
  position: absolute;
  bottom: 84px;
  right: 24px;
  z-index: 100;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  pointer-events: none;
  transition: opacity 0.3s ease, transform 0.3s ease;
}

.voice-orb {
  width: 50px;
  height: 50px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--accent) 0%, var(--purple) 100%);
  box-shadow: 0 0 15px rgba(91, 110, 245, 0.4), 0 0 30px rgba(139, 92, 246, 0.2);
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
  transition: all 0.3s ease;
}

/* Pulsing effect when listening */
.voice-orb.listening {
  animation: orb-listening 2s infinite ease-in-out;
}

/* Talking/recording wave bars */
.voice-orb.recording {
  animation: orb-recording 0.6s infinite alternate ease-in-out;
  box-shadow: 0 0 25px rgba(239, 68, 68, 0.6), 0 0 50px rgba(239, 68, 68, 0.3);
  background: radial-gradient(circle, var(--red) 0%, #b91c1c 100%);
}

/* Speaking glow */
.voice-orb.speaking {
  animation: orb-speaking 1s infinite alternate ease-in-out;
  box-shadow: 0 0 25px rgba(16, 185, 129, 0.6), 0 0 50px rgba(16, 185, 129, 0.3);
  background: radial-gradient(circle, var(--emerald) 0%, #047857 100%);
}

/* Thinking/rotating glow */
.voice-orb.thinking {
  animation: orb-listening 1s infinite ease-in-out;
  box-shadow: 0 0 25px rgba(245, 158, 11, 0.6), 0 0 50px rgba(245, 158, 11, 0.3);
  background: radial-gradient(circle, var(--amber) 0%, #d97706 100%);
}

.voice-orb::before, .voice-orb::after {
  content: '';
  position: absolute;
  inset: -6px;
  border-radius: 50%;
  border: 1px solid rgba(91, 110, 245, 0.3);
  opacity: 0;
  pointer-events: none;
}

.voice-orb.listening::before {
  animation: pulse-ring 2s infinite linear;
}
.voice-orb.listening::after {
  animation: pulse-ring 2s infinite linear 1s;
}

@keyframes orb-listening {
  0%, 100% { transform: scale(1); filter: brightness(1); }
  50% { transform: scale(1.08); filter: brightness(1.2); }
}

@keyframes orb-recording {
  0% { transform: scale(1.02); }
  100% { transform: scale(1.12); }
}

@keyframes orb-speaking {
  0% { transform: scale(1); }
  100% { transform: scale(1.10); }
}

@keyframes pulse-ring {
  0% { transform: scale(0.9); opacity: 1; }
  100% { transform: scale(1.4); opacity: 0; }
}

/* Waveform bars inside orb */
.voice-wave {
  display: flex;
  align-items: center;
  gap: 3px;
  height: 18px;
}
.voice-wave-bar {
  width: 3px;
  height: 4px;
  background: #fff;
  border-radius: 99px;
  transition: height 0.15s ease;
}
.voice-orb.recording .voice-wave-bar:nth-child(1) { animation: wave-bar 0.4s infinite alternate 0.1s; }
.voice-orb.recording .voice-wave-bar:nth-child(2) { animation: wave-bar 0.4s infinite alternate 0.2s; }
.voice-orb.recording .voice-wave-bar:nth-child(3) { animation: wave-bar 0.4s infinite alternate 0.0s; }
.voice-orb.recording .voice-wave-bar:nth-child(4) { animation: wave-bar 0.4s infinite alternate 0.3s; }

.voice-orb.speaking .voice-wave-bar:nth-child(1) { animation: wave-bar-speak 0.5s infinite alternate 0.1s; }
.voice-orb.speaking .voice-wave-bar:nth-child(2) { animation: wave-bar-speak 0.5s infinite alternate 0.2s; }
.voice-orb.speaking .voice-wave-bar:nth-child(3) { animation: wave-bar-speak 0.5s infinite alternate 0.0s; }
.voice-orb.speaking .voice-wave-bar:nth-child(4) { animation: wave-bar-speak 0.5s infinite alternate 0.3s; }

@keyframes wave-bar {
  0% { height: 4px; }
  100% { height: 18px; }
}
@keyframes wave-bar-speak {
  0% { height: 3px; }
  100% { height: 14px; }
}

.voice-orb-status-text {
  font-size: 0.65rem;
  font-weight: 600;
  color: var(--t2);
  text-shadow: 0 2px 4px rgba(0,0,0,0.5);
  letter-spacing: 0.02em;
  background: rgba(12, 18, 32, 0.75);
  padding: 2px 8px;
  border-radius: 99px;
  border: 1px solid var(--border);
  backdrop-filter: blur(8px);
}

/* ── Mobile menu button ── */
.menu-toggle-btn {
  display: none !important;
}

@media (max-width: 768px) {
  .menu-toggle-btn {
    display: inline-flex !important;
    color: var(--t2);
  }
  
  .nova-sidebar {
    position: absolute;
    top: var(--nav-h);
    bottom: 0;
    left: -268px;
    z-index: 1000;
    box-shadow: var(--shadow-md);
    transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    transform: translateX(0);
    height: calc(100% - var(--nav-h));
  }
  
  .nova-sidebar.sidebar-open {
    transform: translateX(268px);
  }
  
  .nova-chat-panel {
    width: 100%;
  }
}
"""

# ── SVG icons ─────────────────────────────────────────────────────────────────
_ICON_NOVA = """<svg viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
  <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>
</svg>"""

_ICON_USER = """<svg viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.6)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
  <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/>
  <circle cx="12" cy="7" r="4"/>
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


def show_login_page(oauth_error: str = None) -> None:
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    is_config_missing = not client_id or client_id.startswith("your_")
    
    with ui.column().classes("w-full h-screen items-center justify-center").style("background: var(--bg); position: relative;"):
        with ui.card().classes("p-8 items-center").style(
            "width: 400px; background: var(--surface2); border: 1px solid var(--border2); border-radius: var(--radius-lg); box-shadow: var(--shadow-md);"
        ):
            # Glowing logo
            with ui.element("div").classes("nova-mark").style("width: 60px; height: 60px; border-radius: 14px; margin-bottom: 12px;"):
                ui.html(_ICON_NOVA).style("width: 32px; height: 32px;")
                
            ui.label(_AGENT_NAME).classes("text-2xl font-bold").style("color: var(--t1); letter-spacing: -0.02em;")
            ui.label("Personal AI Assistant").classes("text-xs").style("color: var(--t3); margin-top: -6px; margin-bottom: 24px;")
            
            if is_config_missing:
                ui.label("Google OAuth Setup Required").classes("text-sm font-semibold").style("color: var(--amber); margin-bottom: 8px;")
                ui.markdown(
                    "To sign in, please configure your Google OAuth credentials in the `.env` file:\n\n"
                    "1. Set `GOOGLE_CLIENT_ID`\n"
                    "2. Set `GOOGLE_CLIENT_SECRET`\n"
                    "3. Restart the application."
                ).classes("text-xs text-left p-3 rounded").style(
                    "color: var(--t2); background: var(--surface3); border: 1px solid var(--border); line-height: 1.6; width: 100%; margin-bottom: 16px;"
                )
            else:
                if oauth_error:
                    error_msg = "Authentication failed. Please try again."
                    if oauth_error == "credentials_missing":
                        error_msg = "OAuth Client ID or Client Secret is missing in .env."
                    elif oauth_error == "state_mismatch":
                        error_msg = "Security session verification failed (state mismatch)."
                    elif oauth_error == "auth_failed":
                        error_msg = "OAuth authorization failed. Check your credentials."
                    ui.label(error_msg).classes("text-xs text-center p-2 rounded").style(
                        "color: var(--red); background: rgba(239, 68, 68, 0.08); border: 1px solid rgba(239, 68, 68, 0.2); width: 100%; margin-bottom: 16px;"
                    )
                
                ui.label("Please sign in to access your personal workspace.").classes("text-xs text-center").style("color: var(--t2); margin-bottom: 20px;")
                
                # Google sign in button
                ui.button(
                    "Sign in with Google",
                    on_click=lambda: ui.navigate.to("/login/google")
                ).classes("w-full").style(
                    "background: #4285F4; color: white; height: 44px; border-radius: var(--radius-sm); font-weight: 600; text-transform: none; font-size: 0.9rem;"
                )


def toggle_sidebar() -> None:
    global _sidebar_el
    if _sidebar_el:
        _sidebar_el.classes(toggle="sidebar-open")


def show_dashboard_page() -> None:
    global _chat_container, _status_label, _status_dot, \
           _history_container, _input_field, _char_count_label, \
           _voice_orb_container, _voice_orb, _voice_orb_text, \
           _sidebar_el

    # ── Navigation bar ────────────────────────────────────────────────────────
    with ui.element("nav").classes("nova-nav"):
        # Left: brand
        with ui.element("div").style("display:flex;align-items:center;gap:10px"):
            # Mobile menu button (visible only on mobile)
            ui.button(icon="menu", on_click=toggle_sidebar).props("flat round dense").classes("menu-toggle-btn")
            
            with ui.element("div").classes("nova-mark"):
                ui.html(_ICON_NOVA)
            with ui.element("div").style("display:flex;flex-direction:column;gap:1px"):
                ui.html(f'<span class="nova-brand-name">{_AGENT_NAME}</span>')
                ui.html('<span class="nova-brand-sub">Personal AI Assistant</span>')

        # Right: User avatar, status badge, and sign-out
        with ui.row().classes("items-center").style("gap: 12px;"):
            user_name = _app.storage.user.get('name', 'User')
            ui.label(f"Hi, {user_name}").classes("text-xs font-semibold").style("color: var(--t2);")
            
            with ui.element("div").classes("status-badge"):
                _status_dot = ui.element("div").classes("status-dot")
                _status_label = ui.label(_STATUS_IDLE).style(
                    "font-size:.73rem;color:var(--t2);letter-spacing:.01em"
                )
                
            # Logout icon button
            ui.button(icon="logout", on_click=lambda: ui.navigate.to("/logout")).props("flat round dense size=sm").style("color: var(--t3);").classes("hover:text-red-400")

    # ── Body shell ────────────────────────────────────────────────────────────
    with ui.element("div").classes("nova-shell"):

        # ── Sidebar ───────────────────────────────────────────────────────────
        with ui.element("aside").classes("nova-sidebar") as _sidebar_el:
            # Header with Title and "New Chat" button
            with ui.row().classes("w-full items-center justify-between").style("padding:.75rem 1rem .25rem;"):
                ui.html('<div class="sidebar-section-label">Previous Chats</div>')
                ui.button("New Chat", icon="add", on_click=_start_new_chat).props("flat dense color=primary").classes("text-xs")
            ui.html('<div class="sidebar-divider"></div>')
            
            with ui.scroll_area().classes("history-scroll"):
                _history_container = ui.column().classes("w-full").style("gap:2px")

        # ── Chat panel ────────────────────────────────────────────────────────
        with ui.element("div").classes("nova-chat-panel"):
            with ui.scroll_area().classes("chat-scroll-area"):
                _chat_container = ui.column().classes("w-full").style("gap:0")
                # Initial render showing empty state (since we start with fresh _thread_id)
                _draw_empty_state()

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
                        ui.button(icon="mic", on_click=_on_mic_click).classes("mic-btn")
                        ui.button("Send", on_click=_on_send).classes("send-btn")
                        # Red stop icon button to cancel current operation
                        ui.button(icon="stop", on_click=cancel_current_operation).props("flat round dense size=md").style("color:var(--red); margin-left: 2px;").classes("stop-btn")

                with ui.element("div").classes("input-footer"):
                    ui.html('<span class="input-hint"><kbd>Ctrl</kbd>+<kbd>Enter</kbd> to send | <kbd>Esc</kbd> to stop</span>')
                    _char_count_label = ui.html('<span class="char-count"></span>')

            # ── Voice Orb Widget Overlay ──────────────────────────────────────
            with ui.element("div").classes("voice-orb-container") as _voice_orb_container:
                with ui.element("div").classes("voice-orb listening") as _voice_orb:
                    with ui.element("div").classes("voice-wave"):
                        ui.element("div").classes("voice-wave-bar")
                        ui.element("div").classes("voice-wave-bar")
                        ui.element("div").classes("voice-wave-bar")
                        ui.element("div").classes("voice-wave-bar")
                _voice_orb_text = ui.label("Listening...").classes("voice-orb-status-text")

        # Keyboard shortcuts: Ctrl+Enter sends, Esc cancels
        ui.keyboard(on_key=_on_key)

    # Load history sidebar on startup
    _refresh_history()


def setup_ui(agent: Any = None) -> None:
    """Build the NiceGUI page. Call this BEFORE ui.run()."""
    global _agent
    if agent is not None:
        _agent = agent

    ui.add_head_html(f"<style>{_CSS}</style>", shared=True)
    ui.add_head_html(f"""
        <title>{_AGENT_NAME} — Personal AI</title>
        <meta name="description" content="{_AGENT_NAME} — your personal AI assistant">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <link href="https://fonts.googleapis.com/icon?family=Material+Icons" rel="stylesheet">
    """, shared=True)

    @ui.page('/')
    def index(oauth_error: str = None) -> None:
        if not _app.storage.user.get('authenticated', False):
            show_login_page(oauth_error)
        else:
            # Ensure the user has an active conversation thread_id
            if 'thread_id' not in _app.storage.user:
                _app.storage.user['thread_id'] = f"session_{int(time.time())}_{uuid.uuid4().hex[:6]}"
            
            # Update last active variables for background threads/voice fallback
            global _last_active_email, _last_active_thread_id
            _last_active_email = _app.storage.user.get('email')
            _last_active_thread_id = _app.storage.user.get('thread_id')
            
            show_dashboard_page()

    # Start sequential message queue worker when NiceGUI starts
    _app.on_startup(_start_worker)


# ── Session & Cancellation Helpers ────────────────────────────────────────────

def _start_new_chat() -> None:
    """Generate a new thread ID, clean up the screen, and load the empty state."""
    new_tid = f"session_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    _app.storage.user['thread_id'] = new_tid
    
    global _last_active_thread_id
    _last_active_thread_id = new_tid
    
    _load_session(new_tid)
    _refresh_history()
    ui.notify("Started new conversation thread.", type="info", position="top-right")


def _select_session(session_id: str) -> None:
    """Switch active conversation and render history bubbles."""
    _app.storage.user['thread_id'] = session_id
    
    global _last_active_thread_id
    _last_active_thread_id = session_id
    
    _load_session(session_id)
    _refresh_history()


def _toggle_pin(session_id: str) -> None:
    """Pin/unpin session in sidebar."""
    from core.memory import toggle_pin_session
    pinned = toggle_pin_session(session_id)
    _refresh_history()
    status = "pinned" if pinned else "unpinned"
    ui.notify(f"Chat {status} successfully.", type="info", position="top-right")


def _delete_session_confirm(session_id: str) -> None:
    """Delete session from database and reset thread if active."""
    from core.memory import delete_session
    delete_session(session_id)
    
    current_tid = _app.storage.user.get('thread_id')
    if current_tid == session_id:
        new_tid = f"session_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        _app.storage.user['thread_id'] = new_tid
        
        global _last_active_thread_id
        _last_active_thread_id = new_tid
        
        _load_session(new_tid)
    _refresh_history()
    ui.notify("Chat conversation deleted.", type="warning", position="top-right")


def _load_session(session_id: str) -> None:
    """Renders the entire conversation of the loaded session ID."""
    global _empty_state_widget
    from core.memory import get_session_messages
    
    if _chat_container is None:
        return
        
    _chat_container.clear()
    _empty_state_widget = None
    messages = get_session_messages(session_id)
    
    with _chat_container:
        if not messages:
            _draw_empty_state()
            return
            
        for msg in messages:
            _add_message_bubble(msg["text"], role="user", source=msg["source"], ts=msg["ts"])
            if msg["response"]:
                _add_message_bubble(msg["response"], role="nova", intent=msg["intent"], ts=msg["ts"])


def _draw_empty_state() -> None:
    """Render empty state template inside chat container."""
    global _empty_state_widget
    with ui.element("div").classes("chat-empty") as _empty_state_widget:
        with ui.element("div").classes("empty-orb"):
            ui.html(_ICON_EMPTY)
        ui.html(f'<div class="empty-title">How can I help you today?</div>')
        ui.html(
            f'<div class="empty-sub">'
            f"I'm {_AGENT_NAME}, your friendly local AI companion. Ask me anything — "
            f"I can control your computer, search the web, manage files, or just talk."
            f"</div>"
        )
        ui.html(
            '<div class="empty-hint">'
            'Press <kbd>Ctrl</kbd> + <kbd>Enter</kbd> to send'
            "</div>"
        )


def cancel_current_operation() -> None:
    """Immediate cancellation: clears the queue, aborts worker thread, and kills active speech."""
    global _worker_task
    
    # 1. Kill active speech (PowerShell, pyttsx3, or pygame)
    from utils.tts import stop_speech
    stop_speech()
    
    # 2. Empty the queue
    while not _message_queue.empty():
        try:
            _message_queue.get_nowait()
            _message_queue.task_done()
        except (asyncio.QueueEmpty, ValueError):
            break

    # 3. Abort the running worker task and respawn a new idle worker
    if _worker_task is not None and not _worker_task.done():
        _worker_task.cancel()
        
    # Re-trigger background worker loop
    _start_worker()
    
    # 4. Reset UI
    _set_status(_STATUS_IDLE, thinking=False)
    ui.notify("Current operations and speech aborted.", type="negative", position="top-right")


# ── Event handlers ────────────────────────────────────────────────────────────

def _on_key(e) -> None:
    """Hotkeys: Ctrl+Enter sends, Escape cancels."""
    if e.key == "Enter" and e.modifiers.ctrl:
        from nicegui import background_tasks
        background_tasks.create(_on_send())
    elif e.key == "Escape":
        cancel_current_operation()


def _on_keyup(e) -> None:
    """Update character count on typing."""
    global _char_count_label, _input_field
    if _char_count_label and _input_field:
        n = len(_input_field.value or "")
        _char_count_label.content = f'<span class="char-count">{n if n else ""}</span>'


async def _on_send() -> None:
    """Handle message submit."""
    global _input_field
    text = (_input_field.value or "").strip()
    if not text:
        return
    _input_field.value = ""
    if _char_count_label:
        _char_count_label.content = '<span class="char-count"></span>'
    await _process_and_render(text, source="chat")


def _on_mic_click() -> None:
    """Triggered when user clicks microphone button manually."""
    ui.notify(
        f"Always-on voice is active! Just say 'hey jarvis' to speak anytime.",
        type="info",
        position="top-right",
        close_button=True,
    )


async def _queue_worker() -> None:
    """Worker task that processes user commands sequentially from the queue."""
    while True:
        try:
            item = await _message_queue.get()
            if isinstance(item, tuple) and len(item) == 4:
                text, source, email, thread_id = item
            else:
                text, source = item
                email, thread_id = _last_active_email, _last_active_thread_id
            await _process_and_render_impl(text, source, email, thread_id)
            _message_queue.task_done()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("[ui] Queue worker error: %s", exc)
            await asyncio.sleep(1)


async def _process_and_render(text: str, source: str = "chat") -> None:
    """Renders user bubble immediately and queues it for sequential processing."""
    global _empty_state_widget
    # 1. Clear empty state if visible
    if _empty_state_widget is not None:
        try:
            _empty_state_widget.delete()
        except Exception:
            pass
        _empty_state_widget = None
            
    # 2. Show user bubble immediately
    _add_message_bubble(text, role="user", source=source)
    
    # Resolve user context safely (email and thread_id)
    email, thread_id = _get_current_user_context()
    
    # 3. Put in FIFO queue
    await _message_queue.put((text, source, email, thread_id))


async def _process_and_render_impl(text: str, source: str, email: str | None, thread_id: str | None) -> None:
    """Send text to the router and update the UI. Run sequentially by the queue worker."""
    global _agent

    _set_status(_STATUS_THINKING, thinking=True)

    # Typing indicator
    typing_el = _add_typing_indicator()

    # 1. Check/create session record in SQLite
    from core.memory import create_session, get_sessions
    s_ids = [s["session_id"] for s in get_sessions(email=email)]
    
    if not thread_id:
        thread_id = f"session_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        
    if thread_id not in s_ids:
        title = text[:30] + ("..." if len(text) > 30 else "")
        create_session(thread_id, title, email=email)
        _refresh_history()

    # 2. Run the (blocking) agent in a thread pool
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            _call_router,
            text,
            source,
            email,
            thread_id,
        )
        typing_el.delete()
        
        # Display agent reply
        _add_message_bubble(result.response, role="nova", intent=result.intent)
        _set_status(_STATUS_IDLE, thinking=False)
        _refresh_history()

        # Speak the response aloud for voice commands only
        if source == "voice":
            from utils.tts import speak
            speak(result.response)

    except asyncio.CancelledError:
        # Task was aborted
        try:
            typing_el.delete()
        except Exception:
            pass
        raise
    except Exception as exc:
        try:
            typing_el.delete()
        except Exception:
            pass
        logger.error("[ui] Processing error: %s", exc)
        _add_message_bubble(f"Error: {exc}", role="nova")
        _set_status(_STATUS_IDLE, thinking=False)


def _call_router(text: str, source: str, email: str | None, thread_id: str | None):
    """Synchronous wrapper for core.router.process_input (called from thread pool)."""
    from core.router import process_input
    return process_input(text, source=source, agent=_agent, thread_id=thread_id, email=email)


# ── UI helpers ────────────────────────────────────────────────────────────────

def _add_message_bubble(
    text: str,
    role: str = "nova",
    source: str = "chat",
    intent: str | None = None,
    ts: str | None = None,
) -> None:
    """Append a chat bubble to the message container."""
    if ts:
        try:
            # Extract HH:MM from ISO timestamp (e.g. 2026-06-19T21:55:26.123 -> 21:55)
            ts_str = ts.split("T")[1][:5]
        except Exception:
            ts_str = time.strftime("%H:%M")
    else:
        ts_str = time.strftime("%H:%M")
        
    icon = _ICON_NOVA if role == "nova" else _ICON_USER
    bubble_cls = "bubble-nova" if role == "nova" else "bubble-user"
    avatar_cls = "avatar-nova" if role == "nova" else "avatar-user"
    row_cls = f"msg-row {role}"

    # Build meta line
    meta_parts = [f'<span>{ts_str}</span>']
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
    """Update the nav status badge and voice orb widget."""
    global _voice_orb, _voice_orb_text
    
    if _status_label:
        _status_label.text = text
    if _status_dot:
        if thinking:
            _status_dot.classes(add="thinking")
        else:
            _status_dot.classes(remove="thinking")
            
    # Send status update to floating desktop orb
    try:
        from utils.orb_manager import update_orb_status
        update_orb_status(text)
    except Exception:
        pass
            
    # Update voice orb
    if _voice_orb and _voice_orb_text:
        _voice_orb_text.text = text
        # Clean classes first
        _voice_orb.classes(remove="listening recording speaking thinking")
        
        text_lower = text.lower()
        if "recording" in text_lower:
            _voice_orb.classes(add="recording")
        elif "speaking" in text_lower:
            _voice_orb.classes(add="speaking")
        elif "thinking" in text_lower or "transcribing" in text_lower:
            _voice_orb.classes(add="thinking")
        else:
            _voice_orb.classes(add="listening")


def _refresh_history() -> None:
    """Reload conversation sessions from SQLite in the sidebar."""
    from core.memory import get_sessions

    if _history_container is None:
        return

    _history_container.clear()
    
    # Resolve user context safely
    email, current_tid = _get_current_user_context()
    sessions = get_sessions(email=email)

    with _history_container:
        if not sessions:
            ui.html(
                '<div style="padding:.75rem 1rem;font-size:.74rem;color:var(--t3)">'
                "No history yet. Start a conversation!"
                "</div>"
            )
            return

        for sess in sessions:
            sid = sess["session_id"]
            title = sess["title"]
            is_pinned = bool(sess["is_pinned"])
            is_active = (sid == current_tid)
            
            # CSS styling states
            bg_color = "rgba(91, 110, 245, 0.08)" if is_active else "transparent"
            border_left = "2.5px solid var(--amber)" if is_pinned else "2.5px solid transparent"
            text_color = "var(--t1)" if is_active else "var(--t2)"
            
            with ui.row().classes("w-full items-center justify-between no-wrap").style(
                f"padding: .5rem .75rem; border-radius: var(--radius-sm); background-color: {bg_color}; border-left: {border_left}; gap: 6px;"
            ):
                # Clickable session title & date
                with ui.column().classes("col grow cursor-pointer").style("overflow:hidden; gap:1px;").on("click", lambda _sid=sid: _select_session(_sid)):
                    ui.label(title).classes("text-xs font-medium").style(f"color: {text_color}; white-space: nowrap; text-overflow: ellipsis; overflow: hidden;")
                    ts_raw = sess["created_at"][:16].replace("T", " ")
                    ui.label(ts_raw).classes("text-[10px]").style("color: var(--t3);")
                    
                # Action buttons (Pin / Delete)
                with ui.row().style("gap: 1px; flex-shrink: 0;"):
                    # Pin icon button
                    pin_icon = "push_pin" if is_pinned else "push_pin"
                    pin_color = "var(--amber)" if is_pinned else "var(--t3)"
                    ui.button(
                        icon=pin_icon, 
                        on_click=lambda _sid=sid: _toggle_pin(_sid)
                    ).props("flat round dense size=sm").style(f"color: {pin_color}; font-size: 15px;")
                    
                    # Delete icon button
                    ui.button(
                        icon="delete", 
                        on_click=lambda _sid=sid: _delete_session_confirm(_sid)
                    ).props("flat round dense size=sm").style("color: var(--red); opacity: 0.6; font-size: 15px;").classes("hover:opacity-100")


# ── Voice status bridge ───────────────────────────────────────────────────────

def set_voice_status(text: str) -> None:
    """Called by the VoiceListener thread to update the status pill."""
    _set_status(text, thinking="Recording" in text or "Transcribing" in text)


def voice_transcript_received(transcript: str) -> None:
    """Called by the VoiceListener thread when a command is transcribed. Schedules UI update safely."""
    from nicegui import background_tasks
    background_tasks.create(_process_and_render(transcript, source="voice"))
