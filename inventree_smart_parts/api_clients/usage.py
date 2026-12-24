"""
Counts the requests to each distributor and recognises a reached limit.

The clients run in threads that must not use the database, so this only collects the
numbers. services/api_usage.py takes them from here and saves them.
"""

import re
import threading
import time
from typing import NamedTuple, Optional

# What distributors allow per day unless they send their own number. TME and LCSC
# publish none. That of element14 is for its basic plan.
DAILY_LIMITS = {"mouser": 1000, "digikey": 1000, "element14": 1000}

_LIMIT = re.compile(r"TooManyRequests|OVER_(QPS|RATE)|rate.?limit exceeded", re.I)
_DAILY = re.compile(r"per day|daily|OVER_RATE", re.I)

_seen = {}
_lock = threading.Lock()


class Limit(NamedTuple):
    is_daily: bool
    seconds: Optional[int]  # until it ends, None if the distributor does not say


def count(source: str, response=None) -> Optional[Limit]:
    """Count a request, without a response if it failed. Return the limit it met."""
    limit = _find_limit(response) if response is not None else None
    now = time.time()
    with _lock:
        seen = _seen.setdefault(source, {"requests": 0})
        seen["requests"] += 1
        seen["time"] = now
        if response is None:
            return None
        history = getattr(getattr(response.raw, "retries", None), "history", ())
        seen["requests"] += len(history)
        allowed = _number(response, "X-RateLimit-Limit")
        remaining = _number(response, "X-RateLimit-Remaining")
        if allowed and remaining is not None:
            seen["limit"], seen["remaining"] = allowed, remaining
        seen["reached"] = bool(limit and limit.is_daily)
        seen["until"] = now + limit.seconds if limit and limit.seconds else None
    return limit


def take() -> dict:
    """Return what was counted since the last call, by source."""
    global _seen
    with _lock:
        seen, _seen = _seen, {}
    return seen


def _find_limit(response) -> Optional[Limit]:
    if response.status_code not in (403, 429):
        return None
    text = str(response.text)
    # Mouser and element14 also answer 403 to a wrong key
    if response.status_code == 403 and not _LIMIT.search(text):
        return None
    return Limit(bool(_DAILY.search(text)), _number(response, "Retry-After"))


def _number(response, header: str) -> Optional[int]:
    try:
        return int(response.headers.get(header))
    except (TypeError, ValueError):
        return None
