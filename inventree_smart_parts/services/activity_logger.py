"""
Activity Logger
===============
Says who did what through SmartParts, and how: in the browser, with an API token,
in a batch or through inventree-mcp.

The log is a file with one JSON object per line, next to InvenTree's configuration.
There it survives plugin updates, and in Docker it is part of the data volume.
Entries are kept for LOG_RETENTION_DAYS.
"""

import fcntl
import json
import logging
import os
import shutil
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger("inventree_smart_parts.logger")

_FILE_NAME = "smart_parts_activity.jsonl"

# Older versions stored the log in the plugin folder. This is also the place if
# InvenTree's folder is not writable.
_OLD_LOG_FILE = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", _FILE_NAME)
)

# The day on which this process last removed old entries
_pruned: Optional[date] = None


# ═══════════════════════════════════════════════════════════════════
#  Internal helpers
# ═══════════════════════════════════════════════════════════════════


def _log_file() -> str:
    from InvenTree.config import get_config_file

    folder = str(get_config_file(create=False).parent)
    if os.access(folder, os.W_OK):
        return os.path.join(folder, _FILE_NAME)
    return _OLD_LOG_FILE


def _retention_days() -> int:
    from plugin import registry

    plugin = registry.get_plugin("smartparts")
    return int(plugin.get_setting("LOG_RETENTION_DAYS")) if plugin else 0


def _path() -> str:
    """Return the log file, after copying the log of an older version there."""
    path = _log_file()
    if not os.path.exists(path) and os.path.exists(_OLD_LOG_FILE):
        shutil.copyfile(_OLD_LOG_FILE, path)
    return path


def _read_lines() -> List[str]:
    """Return the entries as text, oldest first."""
    try:
        with open(_path(), encoding="utf-8") as file:
            return file.readlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        logger.warning(f"Could not read the activity log: {e}")
        return []


def _parse(lines) -> Iterator[Dict[str, Any]]:
    for line in lines:
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            pass  # a line that was cut off


def _remove_old_entries(file) -> None:
    days = _retention_days()
    if days <= 0:
        return
    oldest = (datetime.now() - timedelta(days=days)).isoformat()
    file.seek(0)
    kept = [e for e in _parse(file) if e.get("timestamp", "") >= oldest]
    file.seek(0)
    file.truncate()
    file.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in kept)


# ═══════════════════════════════════════════════════════════════════
#  Public API
# ═══════════════════════════════════════════════════════════════════


def source_of(request) -> str:
    """Return how the request was made: "MCP", "API" or "Web"."""
    try:
        from inventree_mcp.context import has_bound_identity
    except ImportError:
        pass  # inventree-mcp is not installed
    else:
        if has_bound_identity():
            return "MCP"
    return "API" if request.headers.get("Authorization") else "Web"


def log_activity(
    level: str, message: str, details: str = "", user=None, source: str = ""
) -> None:
    """
    Append an entry. A log that cannot be written never stops the action itself.

    Args:
        level:   'INFO', 'WARNING', or 'ERROR'
        message: Short human-readable description
        details: Optional extra context (e.g. error message)
        user:    Who did it
        source:  How it was done, see source_of. "Batch" for a batch.
    """
    global _pruned

    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "level": level.upper(),
        "user": str(user or ""),
        "source": source,
        "message": str(message),
        "details": str(details),
    }
    try:
        with open(_path(), "a+", encoding="utf-8") as file:
            # InvenTree runs in several processes that share the file
            fcntl.flock(file, fcntl.LOCK_EX)
            if _pruned != date.today():
                _remove_old_entries(file)
                _pruned = date.today()
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.warning(f"Could not write to the activity log: {e}. Entry: {entry}")


def get_logs(
    level_filter: Optional[str] = None,
    limit: int = 200,
    user: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Return the entries, newest first.

    Args:
        level_filter: Only entries of this level ('INFO', 'WARNING', 'ERROR')
        limit:        Maximum number of entries to return
        user:         Only entries of the user with this name
    """
    found = []
    for entry in _parse(reversed(_read_lines())):
        if level_filter and entry.get("level") != level_filter.upper():
            continue
        if user and entry.get("user", "").lower() != user.lower():
            continue
        if len(found) >= limit:
            break
        found.append(entry)
    return found


def count_logs() -> int:
    """Return the number of entries."""
    return len(_read_lines())


def clear_logs() -> None:
    """Remove all entries."""
    with open(_path(), "a+", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.truncate(0)


def get_recent(n: int = 10) -> List[Dict[str, Any]]:
    """Return the most recent n entries (newest first). Convenience wrapper."""
    return get_logs(limit=n)
