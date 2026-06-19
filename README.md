# Nova — Personal AI Agent

A modular, local-first personal AI assistant with a chat dashboard, voice wake-word detection, web search, system control, and persistent long-term memory.

---

## Features

| Feature | Technology |
|---|---|
| Chat UI | NiceGUI (browser-based, `localhost:8080`) |
| AI Brain | Google Gemini 2.0 Flash via LangGraph ReAct |
| Persistent Memory | SQLite (LangGraph `SqliteSaver`) |
| Web Search | Tavily |
| System Control | `subprocess` / `pyautogui` |
| Wake Word | Picovoice Porcupine (`"Nova"` or built-in) |
| Speech-to-Text | Faster-Whisper (local, offline) |
| Text-to-Speech | gTTS + pyttsx3 fallback |

---

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

> **Windows audio note**: If `pyaudio` fails to install, use the prebuilt wheel:
> ```bash
> pip install pipwin && pipwin install pyaudio
> ```

### 2. Configure environment

```bash
copy .env.example .env
```

Edit `.env` and fill in:
- `GOOGLE_API_KEY` — from [aistudio.google.com](https://aistudio.google.com/app/apikey)
- `TAVILY_API_KEY` — from [tavily.com](https://tavily.com) (free, 1000 searches/month)
- `PICOVOICE_ACCESS_KEY` — from [console.picovoice.ai](https://console.picovoice.ai) (free)

### 3. Run

```bash
python main.py
```

Opens your browser at **http://localhost:8080**.

---

## Project Structure

```text
personal-ai-agent/
├── .env                    # Your API keys (never commit)
├── .env.example            # Template
├── main.py                 # Entry point
├── requirements.txt
│
├── core/
│   ├── memory.py           # SQLite command history
│   ├── agent_engine.py     # LangGraph + Gemini agent
│   └── router.py           # Intent classification + dispatch
│
├── tools/
│   ├── web_search.py       # Tavily search
│   ├── sys_control.py      # File listing + app launching
│   └── memory_search.py    # Search past commands
│
├── ui/
│   └── app.py              # NiceGUI dashboard
│
├── utils/
│   ├── audio_engine.py     # Wake word + STT
│   └── tts.py              # Text-to-speech
│
└── data/
    ├── history.db          # SQLite (auto-created)
    └── vector_store/       # ChromaDB (Phase 2)
```

---

## Wake Word Setup — "Nova"

The built-in Porcupine keywords (`"porcupine"`, `"alexa"`, etc.) work out of the box.

To use **"Nova"** as the wake word:
1. Sign up at [console.picovoice.ai](https://console.picovoice.ai)
2. Go to **Wake Word** → create a model with keyword `"nova"`
3. Download the `.ppn` file and place it in `utils/`
4. In `.env`, set:
   ```
   WAKE_WORD_PATH=utils/nova_windows.ppn
   ```

---

## Example Commands

| You say/type | What Nova does |
|---|---|
| `"What's the weather in Mumbai?"` | Web search via Tavily |
| `"Open Spotify"` | Launches Spotify |
| `"List files in my Downloads folder"` | Lists directory |
| `"What did I ask about Python yesterday?"` | Queries SQLite history |
| `"Help me write a cover letter"` | General Gemini chat |

---

## Adding New Tools

1. Create `tools/my_tool.py` with a `@tool`-decorated function.
2. Import it in `core/agent_engine.py` and add to the `tools` list.
3. Restart the app — the agent will automatically use the new tool when relevant.

---

## Roadmap

- [ ] Phase 2: ChromaDB semantic memory (RAG over past conversations)
- [ ] Phase 3: Custom "Nova" wake word via Picovoice Console
- [ ] Phase 4: ElevenLabs high-quality TTS
- [ ] Phase 5: Task scheduling ("Remind me at 3pm to…")
