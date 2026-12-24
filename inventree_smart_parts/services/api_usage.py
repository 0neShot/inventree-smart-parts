"""
Shows how many requests are left at each distributor.

The clients count in api_clients/usage.py. Here the numbers of all processes come
together. They are kept for each hour, because not every distributor says when its day
begins: what counts are the last 24 hours.
"""

import logging
import time

from ..api_clients import usage
from . import mapping_store
from .activity_logger import log_activity

logger = logging.getLogger("inventree_smart_parts.services.usage")

API_USAGE = "API_USAGE"
HOUR = 3600
DAY = 24 * HOUR

# Recent Activity has a warning if less than this share is left
LOW = 0.1


def save(plugin) -> None:
    """Add what the clients of this process have counted. Never stops a search."""
    seen = usage.take()
    if not seen:
        return
    limits = {source: _own_limit(plugin, source) for source in seen}
    warnings = []

    def add(saved: dict) -> dict:
        warnings.clear()
        for source, new in seen.items():
            saved[source] = _add(saved.get(source) or {}, new)
            if text := _warning(saved[source], limits[source]):
                warnings.append((source, text))
        return saved

    try:
        mapping_store.update(API_USAGE, add)
    except Exception as e:
        logger.warning(f"Could not save the number of requests: {e}")
        return
    for source, text in warnings:
        log_activity("WARNING", f"Requests to {source}: {text}")


def overview(plugin, sources) -> dict:
    """Return the state of each source, see _state."""
    save(plugin)
    saved = mapping_store.load(API_USAGE)
    return {
        source: _state(saved.get(source) or {}, _own_limit(plugin, source))
        for source in sources
    }


def _own_limit(plugin, source: str) -> int:
    """Return the limit in the settings, 0 for that of the distributor if it sends one."""
    return int(plugin.get_setting(f"{source.upper()}_DAILY_LIMIT") or 0)


def _add(entry: dict, new: dict) -> dict:
    now = new["time"]
    hours = {
        hour: number
        for hour, number in (entry.get("hours") or {}).items()
        if int(hour) * HOUR > now - DAY
    }
    hour = str(int(now // HOUR))
    hours[hour] = hours.get(hour, 0) + new["requests"]
    entry = {**entry, "hours": hours}
    if "remaining" in new:
        entry.update(limit=new["limit"], remaining=new["remaining"], told=now)
    if "reached" in new:
        entry["reached"] = now if new["reached"] else None
        entry["until"] = new["until"]
    return entry


def _state(entry: dict, own_limit: int) -> dict:
    """
    Return the requests of the last 24 hours, the limit and what is left of it (None if
    unknown), whether it is reached, until when (seconds since 1970) and a text.
    """
    now = time.time()
    used = sum(
        number
        for hour, number in (entry.get("hours") or {}).items()
        if int(hour) * HOUR > now - DAY
    )
    until = entry.get("until")
    reached = entry.get("reached")
    is_reached = bool(reached) and now < (until or reached + DAY)
    is_over = bool(reached) and not is_reached

    told = entry.get("told", 0) > now - DAY and not is_over
    limit = own_limit or entry.get("limit")
    if told:
        limit = min(limit, entry["limit"])
    if is_reached:
        remaining = 0
    elif told:
        # The distributor also knows the requests of other programs
        remaining = max(0, entry["remaining"] - (entry["limit"] - limit))
    elif limit and not is_over:
        remaining = max(0, limit - used)
    else:
        remaining = None

    state = {
        "requests": used,
        "limit": limit,
        "remaining": remaining,
        "reached": is_reached,
        "until": until if is_reached else None,
        "low": remaining is not None and bool(limit) and remaining < limit * LOW,
    }
    return {**state, "text": _describe(state)}


def _describe(state: dict) -> str:
    from datetime import datetime, timezone

    from django.utils.timezone import localtime

    if state["reached"]:
        if not state["until"]:
            return "Daily limit reached"
        end = localtime(datetime.fromtimestamp(state["until"], timezone.utc))
        return f"Daily limit reached until {end:%Y-%m-%d %H:%M}"
    if state["remaining"] is not None:
        return f"{state['remaining']} of {state['limit']} requests left today"
    return f"{state['requests']} requests in the last 24 hours"


def _warning(entry: dict, own_limit: int) -> str:
    """Return a text the first time that little is left, and that nothing is."""
    state = _state(entry, own_limit)
    kind = "reached" if state["reached"] else "low" if state["low"] else None
    warned = entry.get("warned") or {}
    if not kind or warned.get(kind, 0) > time.time() - DAY:
        return ""
    entry["warned"] = {**warned, kind: time.time()}
    return state["text"]
