"""Tells what is missing for SmartParts to work completely."""

from . import api_usage, part_search

# What does not work if a switch of InvenTree is off
_SWITCHES = (
    (
        "ENABLE_PLUGINS_URL",
        "URL integration",
        "The pages and the API of SmartParts are missing.",
    ),
    (
        "ENABLE_PLUGINS_INTERFACE",
        "interface integration",
        "The tabs on parts, assemblies and companies are missing, and scans are not "
        "noticed.",
    ),
    (
        "ENABLE_PLUGINS_EVENTS",
        "event integration",
        "SmartParts does not learn from parts that are moved to another category, does "
        "not complete new parts, and does not add new parts of direct suppliers.",
    ),
)


def checks(plugin) -> list:
    """Return "name", "ok" and "text" of each check. The text is empty if it is ok."""
    from common.models import InvenTreeSetting
    from InvenTree.status import is_worker_running

    found = [
        _check(
            name[0].upper() + name[1:],
            InvenTreeSetting.get_setting(key),
            f"'Enable {name}' is off in InvenTree. {effect}",
        )
        for key, name, effect in _SWITCHES
    ]
    found.append(
        _check(
            "Background worker",
            is_worker_running(),
            "InvenTree's background worker does not run. BOM and batch imports wait, "
            "and SmartParts does not learn from changes.",
        )
    )
    found.append(
        _check(
            "Distributors",
            any(part_search.is_ready(plugin, s) for s in part_search.SOURCES),
            "No distributor is enabled and has its keys, so no part can be found.",
        )
    )
    default = plugin.get_setting("DEFAULT_CATEGORY")
    if default:
        found.append(
            _check(
                "Default category",
                part_search.default_category_id(plugin),
                f"There is no category '{default}'. Parts whose category is not "
                "certain need a choice.",
            )
        )
    return found


def distributors(plugin) -> list:
    """
    Return each distributor with its state and the requests that are left, see
    api_usage. The state is "ready", "off", or "no_key" if its key is missing.
    """
    ready = [s for s in part_search.SOURCES if part_search.is_ready(plugin, s)]
    left = api_usage.overview(plugin, ready)

    def state(source: str) -> str:
        if source in ready:
            return "ready"
        return "no_key" if plugin.get_setting(f"{source.upper()}_ENABLED") else "off"

    return [
        {
            "source": source,
            "name": part_search.NAMES[source],
            "state": state(source),
            "left": left.get(source),
        }
        for source in part_search.SOURCES
    ]


def _check(name: str, ok, problem: str) -> dict:
    return {"name": name, "ok": bool(ok), "text": "" if ok else problem}
