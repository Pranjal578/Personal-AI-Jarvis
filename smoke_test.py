# -*- coding: utf-8 -*-
"""
smoke_test.py
-------------
Quick sanity check -- verifies imports and SQLite memory work
WITHOUT needing API keys. Run this before setting up .env.

Usage:
  python smoke_test.py
"""

import sys
import os
# Force UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

print("Python:", sys.version)
print()

OK   = "[OK]"
FAIL = "[FAIL]"

# 1. Core imports
print("1. Testing imports...")
try:
    from core.memory import init_db, save_command, get_history
    print(f"   {OK} core.memory")
except Exception as e:
    print(f"   {FAIL} core.memory: {e}")

try:
    from tools.sys_control import list_files_tool
    print(f"   {OK} tools.sys_control")
except Exception as e:
    print(f"   {FAIL} tools.sys_control: {e}")

try:
    import nicegui
    print(f"   {OK} nicegui v{nicegui.__version__}")
except Exception as e:
    print(f"   {FAIL} nicegui: {e}")

try:
    import langchain
    print(f"   {OK} langchain v{langchain.__version__}")
except Exception as e:
    print(f"   {FAIL} langchain: {e}")

try:
    import langgraph
    print(f"   {OK} langgraph v{langgraph.__version__}")
except Exception as e:
    print(f"   {FAIL} langgraph: {e}")

# 2. SQLite memory
print()
print("2. Testing SQLite memory...")
try:
    os.environ["_TEST_DB"] = "1"
    init_db()
    row_id = save_command("Hello Nova", source="chat", intent="chat")
    rows = get_history(limit=5)
    assert len(rows) > 0
    assert rows[0]["text"] == "Hello Nova"
    print(f"   {OK} Saved & retrieved row id={row_id}")
except Exception as e:
    print(f"   {FAIL} SQLite: {e}")

# 3. File listing tool (no API key needed)
print()
print("3. Testing file listing tool...")
try:
    result = list_files_tool.invoke({"path": "."})
    assert "main.py" in result or "requirements.txt" in result
    print(f"   {OK} list_files_tool works")
    preview = result[:120].replace("\n", " | ")
    print(f"   {preview}")
except Exception as e:
    print(f"   {FAIL} list_files_tool: {e}")

print()
print("All checks done! Now set your API keys in .env and run: python main.py")
