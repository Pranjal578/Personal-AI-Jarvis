"""
tools/file_ops.py
──────────────────
Local file system operations: reading, writing, and recursively finding files.
"""

from __future__ import annotations

import glob
import os
from pathlib import Path
from langchain_core.tools import tool


@tool
def read_file_tool(file_path: str, max_lines: int = 100) -> str:
    """
    Read the content of a local file.

    Args:
        file_path: Absolute or relative path to the file.
        max_lines: Maximum number of lines to read. Defaults to 100.

    Returns:
        The content of the file or an error message.
    """
    try:
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            return f"Error: File does not exist: {path}"
        if not path.is_file():
            return f"Error: Path is not a file: {path}"

        # Attempt to read with different encodings
        content = ""
        for encoding in ("utf-8", "latin-1", "cp1252"):
            try:
                with open(path, "r", encoding=encoding) as f:
                    lines = [next(f) for _ in range(max_lines)]
                content = "".join(lines)
                break
            except UnicodeDecodeError:
                continue
            except StopIteration:
                # File is shorter than max_lines, read the rest
                try:
                    with open(path, "r", encoding=encoding) as f2:
                        content = f2.read()
                except Exception:
                    pass
                break
        else:
            return f"Error: Could not decode file '{file_path}' (unsupported encoding or binary file)."

        # Count total lines safely
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                total_lines = sum(1 for _ in f)
        except Exception:
            total_lines = len(content.splitlines())

        suffix = f"\n[... Truncated, read {max_lines} of {total_lines} lines ...]" if total_lines > max_lines else ""
        return f"Content of {path}:\n---\n{content}{suffix}\n---"

    except Exception as e:
        return f"Error reading file: {e}"


@tool
def write_file_tool(file_path: str, content: str, append: bool = False) -> str:
    """
    Write or append text content to a local file.

    Args:
        file_path: Absolute or relative path to the file.
        content: The text content to write or append.
        append: If True, appends the content; otherwise, overwrites. Defaults to False.

    Returns:
        A confirmation message or an error message.
    """
    try:
        path = Path(file_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)

        mode = "a" if append else "w"
        with open(path, mode, encoding="utf-8") as f:
            f.write(content)

        action = "Appended to" if append else "Wrote to"
        return f"{action} file '{path}' successfully."

    except Exception as e:
        return f"Error writing to file: {e}"


@tool
def find_files_tool(search_dir: str, pattern: str) -> str:
    """
    Search for files matching a pattern recursively within a directory.

    Args:
        search_dir: The directory to search inside.
        pattern: The glob pattern to search for (e.g. '*.txt', 'report*').

    Returns:
        A formatted list of matching files or an error message.
    """
    try:
        base_dir = Path(search_dir).expanduser().resolve()
        if not base_dir.exists():
            return f"Error: Directory does not exist: {base_dir}"
        if not base_dir.is_dir():
            return f"Error: Path is not a directory: {base_dir}"

        matches = []
        search_pattern = os.path.join(base_dir, "**", pattern)
        for filepath in glob.iglob(search_pattern, recursive=True):
            if os.path.isfile(filepath):
                rel_path = os.path.relpath(filepath, base_dir)
                matches.append(rel_path)
                if len(matches) >= 50:
                    break

        if not matches:
            return f"No files matching '{pattern}' found in '{base_dir}'."

        result = [f"Found {len(matches)} files matching '{pattern}' in '{base_dir}':"]
        for match in matches:
            result.append(f"  - {match}")
        if len(matches) >= 50:
            result.append("  [... listing truncated to first 50 results ...]")
        return "\n".join(result)

    except Exception as e:
        return f"Error searching files: {e}"
