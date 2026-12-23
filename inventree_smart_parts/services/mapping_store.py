"""
Storage for the lists that grow while SmartParts learns.

They are kept in the metadata of the plugin's database entry, not in the plugin
settings: a setting holds at most 2000 characters and is shown in full on the
settings page.
"""

import json
import logging

logger = logging.getLogger("inventree_smart_parts")

PLUGIN_KEY = "smartparts"

# The names are the keys of the settings that held these lists up to version 1.2.0.
CATEGORY_SYNONYMS = "CATEGORY_SYNONYMS"
LEARNED_CATEGORIES = "LEARNED_CATEGORY_MAPPINGS"
LEARNED_PARAMETERS = "LEARNED_PARAMETER_MAPPINGS"
UNKNOWN_PARAMETERS = "TRACKED_UNKNOWN_PARAMETERS"


def parse(text: str) -> dict:
    """Read a list from JSON text. Raises ValueError if it is not usable."""
    data = json.loads(text)

    # Synonyms may also be written as [{"from": "MLCC", "to": "Ceramic Capacitor"}]
    if isinstance(data, list) and all(isinstance(item, dict) for item in data):
        data = {
            item["from"]: item["to"]
            for item in data
            if item.get("from") and item.get("to")
        }

    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def load(name: str) -> dict:
    """Return the list with this name."""
    from plugin.models import PluginConfig

    metadata = (
        PluginConfig.objects.filter(key=PLUGIN_KEY)
        .values_list("metadata", flat=True)
        .first()
    )
    return _read(metadata, name)


def save(name: str, entries: dict) -> None:
    """Replace the whole list."""
    update(name, lambda _: entries)


def update(name: str, change) -> None:
    """Replace the list with the result of change(list), safe against parallel writes."""
    from django.db import transaction
    from plugin.models import PluginConfig

    with transaction.atomic():
        config = PluginConfig.objects.select_for_update().get(key=PLUGIN_KEY)
        metadata = dict(config.metadata or {})
        lists = dict(metadata.get(PLUGIN_KEY) or {})
        lists[name] = change(_read(metadata, name))
        metadata[PLUGIN_KEY] = lists

        # Not config.save(), which can reload all plugins.
        PluginConfig.objects.filter(pk=config.pk).update(metadata=metadata)


def _read(metadata, name: str) -> dict:
    lists = (metadata or {}).get(PLUGIN_KEY) or {}
    return dict(lists[name]) if name in lists else _read_old_setting(name)


def _read_old_setting(name: str) -> dict:
    """Read a list that version 1.2.0 or older saved and nobody changed since."""
    from plugin.models import PluginSetting

    text = (
        PluginSetting.objects.filter(plugin__key=PLUGIN_KEY, key=name)
        .values_list("value", flat=True)
        .first()
    )
    try:
        return parse(text) if text else {}
    except ValueError as e:
        logger.warning(f"Could not read the old setting {name}: {e}")
        return {}
