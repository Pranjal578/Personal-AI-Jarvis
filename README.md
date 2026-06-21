# ⚡ Jarvis — Personal AI Companion

Jarvis is a modular, local-first personal AI assistant featuring a beautiful NiceGUI Web Chat UI, a transparent floating desktop companion orb, local wake-word voice activation, system orchestration tools, secure Google OAuth gatekeeping, and containerized deployment pipelines.

---

## Key Features

| Feature | Technology & Highlights |
| :--- | :--- |
| **Web Chat Dashboard** | Built with **NiceGUI** featuring premium glassmorphism aesthetics, responsive mobile navigation drawers, and session-tracked chat streams. |
| **Desktop Companion Orb** | A frameless, transparent, always-on-top **Tkinter** desktop widget that moves across monitors, saves coordinates, and animates audio states (listening, thinking, speaking) at 30 FPS. |
| **Google OAuth Gatekeeper** | Secure local user gatekeeping using **Google OAuth 2.0** workflow to verify users and limit dashboard access. |
| **Local Wake Word** | Always-on, local wake-word detection powered by **OpenWakeWord** (defaults to `"Hey Jarvis"`). |
| **Speech-to-Text (STT)** | Local, offline speech transcription powered by **Faster-Whisper** (no cloud API keys needed for voice transcription). |
| **Text-to-Speech (TTS)** | Vocalized responses utilizing **ElevenLabs API** with offline fallback to **gTTS** and **pyttsx3**. |
| **Agentic Brain** | Google Gemini (e.g., `gemini-2.5-flash`) orchestrating complex workflows via a **LangGraph** ReAct loop. |
| **System Orchestration** | PyAutoGUI-based tools for screen capture (and description), mouse movement, click simulation, keyboard typing, hotkey executions, and audio levels. |
| **Session Memory** | Thread-safe SQLite databases storing session history, chat transcripts, and settings locally on your machine. |

---

## Project Structure

```bash
├── core/
│   ├── agent_engine.py      # LangGraph ReAct agent builder, Gemini LLM config & tools registration
│   ├── memory.py            # SQLite database schema, session management, and history retrieval
│   └── router.py            # Custom NiceGUI web router, Google OAuth redirect, and token validation
├── tools/
│   ├── file_ops.py          # Tools for local file read, write, append, search, and directory navigation
│   ├── memory_search.py     # Session history lookup tool for the agent
│   ├── os_control.py        # PyAutoGUI controls (mouse clicks, movement, keystrokes, screenshots)
│   ├── sys_control.py       # Application launching and active directory listings
│   └── web_search.py        # Live internet search tool powered by Tavily API
├── ui/
│   ├── app.py               # Main NiceGUI dashboard, chat views, OAuth setup, and settings UI
│   └── orb.py               # Transparent Tkinter UI code for the animated desktop widget
├── utils/
│   ├── audio_engine.py      # sounddevice listener thread, OpenWakeWord daemon, and Faster-Whisper transcriber
│   ├── orb_manager.py       # Lifecycle manager for spawning, status forwarding, and terminating the orb process
│   └── tts.py               # Speech generator (ElevenLabs / gTTS / pyttsx3) with offline fallbacks
├── data/                    # Generated database files, orb settings, and logs (git-ignored)
├── Dockerfile               # Container build configuration for standard deployments
├── docker-compose.yml       # Docker compose setup supporting hybrid or pure container execution
├── build_app.py             # Packaging script to bundle Jarvis into a standalone executable (PyInstaller)
├── launch_desktop.bat       # One-click launch script for native Windows runtimes
├── main.py                  # Core backend entry point: starts db, builds agent, and fires up servers
└── requirements.txt         # Comprehensive Python dependency list
```

---

## Prerequisites & Installation

### 1. Python Environment Setup

Jarvis requires **Python 3.11** (recommended). Install the system dependencies and Python packages in a virtual environment:

```bash
# Clone the repository
git clone https://github.com/Pranjal578/Personal-AI-Jarvis.git
cd "Personal-AI-Jarvis"

# Create a virtual environment
python -m venv .venv

# Activate the environment (Windows)
.venv\Scripts\activate

# Upgrade package manager and install dependencies
pip install --upgrade pip
pip install -r requirements.txt
```

### 2. System Audio Dependencies

Make sure you have your recording/playback drivers installed.

* **Windows**: standard audio drivers work out-of-the-box via `sounddevice`.
* **Linux/Docker**: requires `portaudio19-dev`, `libasound2-dev`, and `ffmpeg`.

---

## Configuration (.env)

Copy the placeholder file or create a `.env` in the root directory:

```env
# ── Google Gemini LLM API ───────────────────────────────────────────────────
# Obtain a free key at: https://aistudio.google.com/app/apikey
GOOGLE_API_KEY=your_google_api_key_here

# ── Tavily Live Search ───────────────────────────────────────────────────────
# Get a key at: https://tavily.com (Free tier: 1000 searches/mo)
TAVILY_API_KEY=your_tavily_key_here

# ── Wake Word & Speech-to-Text ──────────────────────────────────────────────
# Available models: hey_jarvis, alexa, hey_mycroft, hey_rhasspy
WAKE_WORD=hey_jarvis
WAKE_WORD_THRESHOLD=0.5
# Faster-Whisper models: tiny (fastest), base (recommended), small (accurate)
WHISPER_MODEL=base

# ── Speech Synthesis (TTS) ──────────────────────────────────────────────────
# Leave blank to fallback to local offline speech (gTTS / pyttsx3)
ELEVENLABS_API_KEY=

# ── Agent Orchestration ─────────────────────────────────────────────────────
AGENT_NAME=Jarvis
GEMINI_MODEL=gemini-2.5-flash

# ── Google OAuth Gateway ────────────────────────────────────────────────────
# Create OAuth 2.0 Credentials in the Google Cloud Console (https://console.cloud.google.com)
# Set redirect URI to: http://localhost:8080/oauth2callback
GOOGLE_CLIENT_ID=your_google_client_id
GOOGLE_CLIENT_SECRET=your_google_client_secret
GOOGLE_REDIRECT_URI=http://localhost:8080/oauth2callback
STORAGE_SECRET=set_a_secure_random_string_here
```

---

## 🚀 Running Jarvis

### A. Native Windows Run (Recommended)

You can launch the entire ecosystem (NiceGUI Dashboard + Wake Word Daemon + Interactive Orb) with one command or shortcut:

```bash
# Run via python
python main.py

# Or double-click the launcher batch script:
launch_desktop.bat
```

* The Web Dashboard will launch at: **<http://localhost:8080>**
* The Desktop Orb will display in the bottom-right corner of your monitor.

---

## Docker Deployment

### 1. Hybrid Deployment (Highly Recommended)

This mode runs the resource-heavy backend services (Gemini agent, Whisper transcription models, SQLite servers) in a Docker container, while running the lightweight audio listener and Tkinter orb UI natively on your Windows host.

1. Build and start the backend:

   ```bash
   docker-compose up --build
   ```

2. Spawn the desktop companion orb locally on the Windows host:

   ```bash
   .venv\Scripts\python ui/orb.py
   ```

### 2. Pure Docker Deployment (WSLg Forwarding)

To run the full app (including the Tkinter UI and microphone input) inside Docker:

1. Uncomment the WSLg X11/Wayland volume mounts and PulseAudio sockets in `docker-compose.yml`.
2. Start the container:

   ```bash
   docker-compose up --build
   ```

---

## Standalone Executable Packaging

Compile Jarvis into a distributable, standalone Windows application bundle (`.exe`) that executes without requiring a Python installation:

```bash
# Activate virtual environment
.venv\Scripts\activate

# Run the automated build pipeline
python build_app.py
```

### Build Deliverables

* **`dist/Jarvis/`**: The complete application directory.
* **`dist/Jarvis/Jarvis.exe`**: Main agent engine + NiceGUI dashboard backend.
* **`dist/Jarvis/orb.exe`**: Standalone companion orb executable.
* **`dist/Jarvis/data/`**: Configuration and local memory workspace.

---

## Companion Orb Controls

The floating Tkinter desktop orb is highly interactive and provides key visual feedback for background states:

* **Green / Pulsing**: Idle & Listening for the Wake Word.
* **Blue / Rotating**: Processing & Thinking (sending prompt to Gemini).
* **Yellow / Expanding**: Speaking (synthesizing text to audio output).
* **Red / Solid**: Error or API key missing state.

### Mouse Commands

* **Left-Click**: Manually triggers listening mode (skips wake word) or interrupts current speech.
* **Double-Click**: Instantly opens the NiceGUI dashboard in your default browser.
* **Click & Drag**: Reposition the orb anywhere across multi-monitor setups. Position is saved automatically in `data/orb_settings.json`.
* **Right-Click**: Displays a custom context menu:
  * *Open Dashboard*
  * *Manual Listen*
  * *Reset Position* (Resets coordinates to defaults)
  * *Close Orb*
  * *Exit Jarvis* (Shuts down backend & UI completely)

---

## Adding Custom Tools

To extend Jarvis's capabilities, add a new Python file in `tools/` and define your tool function decorated with `@tool` from `langchain_core.tools`.

Example (`tools/my_tool.py`):

```python
from langchain_core.tools import tool

@tool
def calculate_metrics(data: str) -> str:
    """Useful when you need to calculate specialized workspace metrics."""
    return f"Processed metrics: {data}"
```

Then register it inside [agent_engine.py](file:///d:/Program%20Files/code/projects/personal%20AI/core/agent_engine.py):

1. Import your tool: `from tools.my_tool import calculate_metrics`
2. Add it to the list: `tools = [..., calculate_metrics]`
