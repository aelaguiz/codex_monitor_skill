#!/usr/bin/env python3
"""Monitor active Codex CLI sessions from ~/.codex/sessions"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

def get_sessions_dir():
    """Get today's sessions directory."""
    codex_home = os.environ.get("CODEX_HOME", os.path.expanduser("~/.codex"))
    today = datetime.now()
    return Path(codex_home) / "sessions" / f"{today.year}" / f"{today.month:02d}" / f"{today.day:02d}"

def extract_tid(filename: str) -> str:
    """Extract thread ID from rollout filename like rollout-2026-01-29T21-44-34-019c0d00-aedf-7133-bf55-0c4f767f764f.jsonl"""
    # Format: rollout-YYYY-MM-DDTHH-MM-SS-UUID.jsonl
    # UUID is the last part after the timestamp
    parts = filename.replace(".jsonl", "").split("-")
    # Skip "rollout", date parts (3), time parts after T (3), then UUID starts
    # rollout-2026-01-29T21-44-34-019c0d00-aedf-7133-bf55-0c4f767f764f
    if len(parts) >= 7:
        # UUID is everything from index 6 onwards
        return "-".join(parts[6:])
    return filename

def parse_session_file(filepath: Path) -> dict:
    """Parse a session JSONL file and extract key info."""
    info = {
        "file": filepath.name,
        "size": filepath.stat().st_size,
        "mtime": datetime.fromtimestamp(filepath.stat().st_mtime),
        "tid": extract_tid(filepath.name),
        "cwd": None,
        "model": None,
        "last_user_msg": None,
        "last_user_ts": None,
        "last_codex_msg": None,
        "last_codex_ts": None,
        "status": "unknown",
        "has_reasoning": False,
        "has_function_call": False,
        "has_input_wait": False,
    }

    try:
        with open(filepath, "r", errors="replace") as f:
            # Read first line for metadata
            first_line = f.readline()

            # For large files, seek to end and read last chunk
            f.seek(0, 2)  # Seek to end
            file_size = f.tell()

            # Read last 500KB for messages (should be plenty)
            chunk_size = min(500_000, file_size)
            f.seek(max(0, file_size - chunk_size))
            if file_size > chunk_size:
                f.readline()  # Skip partial line
            tail_content = f.read()
            lines = tail_content.splitlines()
    except Exception as e:
        info["error"] = str(e)
        return info

    # Parse first line for session metadata
    if first_line:
        try:
            first = json.loads(first_line)
            if first.get("type") == "session_meta":
                payload = first.get("payload", {})
                info["cwd"] = payload.get("cwd")
                info["model"] = payload.get("model_provider")
                info["started"] = payload.get("timestamp")
        except json.JSONDecodeError:
            pass

    # Scan recent lines for working status
    recent_lines = lines[-50:] if len(lines) > 50 else lines
    for line in recent_lines:
        try:
            data = json.loads(line)
            if data.get("type") == "response_item":
                payload = data.get("payload", {})
                item_type = payload.get("type")
                if item_type == "reasoning":
                    info["has_reasoning"] = True
                elif item_type == "function_call":
                    info["has_function_call"] = True
            elif data.get("type") == "event_msg":
                payload = data.get("payload", {})
                if payload.get("type") == "input_wait":
                    info["has_input_wait"] = True
        except json.JSONDecodeError:
            continue

    # Scan tail chunk for last user/codex messages
    for line in lines:
        try:
            data = json.loads(line)
            ts = data.get("timestamp")

            if data.get("type") == "event_msg":
                payload = data.get("payload", {})
                if payload.get("type") == "user_message":
                    msg = payload.get("message", "")
                    if msg:
                        info["last_user_msg"] = msg[:150]
                        info["last_user_ts"] = ts

            elif data.get("type") == "response_item":
                payload = data.get("payload", {})
                if payload.get("type") == "message":
                    content = payload.get("content", [])
                    for c in content:
                        if c.get("type") == "output_text":
                            text = c.get("text", "")
                            if text:
                                info["last_codex_msg"] = text[:150]
                                info["last_codex_ts"] = ts

        except json.JSONDecodeError:
            continue

    # Determine status
    if info["has_input_wait"]:
        info["status"] = "⏸️  WAITING"
    elif info["has_reasoning"] or info["has_function_call"]:
        info["status"] = "🔄 WORKING"
    else:
        info["status"] = "💤 IDLE"

    return info

def format_size(size: int) -> str:
    """Format file size in human-readable form."""
    for unit in ["B", "K", "M", "G"]:
        if size < 1024:
            return f"{size:>4.0f}{unit}"
        size /= 1024
    return f"{size:.0f}T"

def format_time(dt: datetime) -> str:
    """Format datetime for display."""
    return dt.strftime("%H:%M:%S")

def format_ts(ts_str: str) -> str:
    """Format ISO timestamp string."""
    if not ts_str:
        return "??:??:??"
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S")
    except:
        return "??:??:??"


def wrap_text(text: str, width: int = 65) -> list[str]:
    """Wrap text to specified width, preserving words where possible."""
    # Normalize whitespace
    text = " ".join(text.split())

    if len(text) <= width:
        return [text]

    lines = []
    while text:
        if len(text) <= width:
            lines.append(text)
            break

        # Find last space within width
        split_at = text.rfind(" ", 0, width)
        if split_at == -1:
            split_at = width

        lines.append(text[:split_at])
        text = text[split_at:].lstrip()

    return lines

def run_monitor(watch_mode=False):
    """Run the session monitor once."""
    sessions_dir = get_sessions_dir()

    if not sessions_dir.exists():
        print(f"No sessions directory found: {sessions_dir}")
        return False

    # Get all JSONL files, sorted by mtime (newest first)
    files = sorted(sessions_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)

    if not files:
        print("No session files found.")
        return False

    now = datetime.now()
    active_threshold = 300  # 5 minutes

    if watch_mode:
        print("\033[2J\033[H", end="")  # Clear screen

    print(f"{'='*72}")
    print(f"CODEX SESSION MONITOR - {now.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*72}")
    print()

    active_sessions = []

    for filepath in files:
        mtime = datetime.fromtimestamp(filepath.stat().st_mtime)
        age_seconds = (now - mtime).total_seconds()

        if age_seconds < active_threshold:
            info = parse_session_file(filepath)
            info["age_seconds"] = age_seconds
            active_sessions.append(info)

    if not active_sessions:
        print("No active sessions (none modified in last 5 minutes).")
        print(f"\nTotal session files today: {len(files)}")
        return True

    print(f"ACTIVE SESSIONS: {len(active_sessions)}")
    print()

    for info in active_sessions:
        tid_short = info["tid"][:8] if info["tid"] else "unknown"
        cwd_short = os.path.basename(info["cwd"]) if info["cwd"] else "?"
        size_str = format_size(info["size"])
        mtime_str = format_time(info["mtime"])
        age_str = f"{int(info['age_seconds'])}s" if info['age_seconds'] < 60 else f"{int(info['age_seconds']//60)}m"

        print(f"┌─ {tid_short} │ {cwd_short:<12} │ {size_str} │ {info['status']} │ {mtime_str} ({age_str} ago)")

        if info.get("last_user_msg"):
            ts = format_ts(info.get("last_user_ts"))
            msg = info["last_user_msg"][:250]
            lines = wrap_text(msg, width=65)[:3]  # Max 3 lines
            print(f"│  [{ts}] 👤 {lines[0]}")
            for line in lines[1:]:
                print(f"│              {line}")

        if info.get("last_codex_msg"):
            ts = format_ts(info.get("last_codex_ts"))
            msg = info["last_codex_msg"][:250]
            lines = wrap_text(msg, width=65)[:3]  # Max 3 lines
            print(f"│  [{ts}] 🤖 {lines[0]}")
            for line in lines[1:]:
                print(f"│              {line}")
        elif info["status"] == "🔄 WORKING":
            print(f"│  🤖 (executing tools...)")

        print("└" + "─" * 70)
        print()

    print(f"{'─'*72}")
    print(f"Total session files today: {len(files)}")
    return True


def main():
    import argparse
    import time

    parser = argparse.ArgumentParser(description="Monitor active Codex CLI sessions")
    parser.add_argument("-w", "--watch", action="store_true", help="Watch mode - refresh every 5 seconds")
    parser.add_argument("-n", "--interval", type=int, default=5, help="Refresh interval in seconds (default: 5)")
    args = parser.parse_args()

    if args.watch:
        try:
            while True:
                run_monitor(watch_mode=True)
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\nStopped.")
    else:
        run_monitor(watch_mode=False)


if __name__ == "__main__":
    main()
