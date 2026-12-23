"""
Part Search
===========
Asks the distributors for a part and finds the category for it. The dashboard, the
API and the batch all use this, so that they find the same.
"""

import logging
from typing import Dict, List, Optional, Tuple, Union

from ..api_clients.base import ApiError, BaseApiClient, PartData
from . import mapping_store
from .category_mapper import fuzzy_match_category
from .data_merger import merge_part_data, split_by_part

logger = logging.getLogger("inventree_smart_parts.services.search")

SOURCES = ("mouser", "digikey", "lcsc", "element14", "tme")

# Settings without which a source cannot be searched
_KEYS = {
    "mouser": ("MOUSER_API_KEY",),
    "digikey": ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET"),
    "lcsc": (),
    "element14": ("ELEMENT14_API_KEY",),
    "tme": ("TME_API_TOKEN", "TME_API_SECRET"),
}

# What each source answered: the part, None if it has none, or an error message
SourceResults = Dict[str, Union[PartData, None, str]]


def create_client(plugin, source: str) -> BaseApiClient:
    """Return the client for one of SOURCES with the settings of the plugin."""
    from common.currency import currency_code_default

    from .. import api_clients

    setting = plugin.get_setting
    if source == "mouser":
        return api_clients.MouserClient(api_key=setting("MOUSER_API_KEY"))
    if source == "digikey":
        return api_clients.DigiKeyClient(
            client_id=setting("DIGIKEY_CLIENT_ID"),
            client_secret=setting("DIGIKEY_CLIENT_SECRET"),
            currency=currency_code_default(),
        )
    if source == "lcsc":
        return api_clients.LCSCClient()
    if source == "element14":
        return api_clients.Element14Client(
            api_key=setting("ELEMENT14_API_KEY"),
            store_name=setting("ELEMENT14_STORE") or "uk.farnell.com",
        )
    if source == "tme":
        return api_clients.TMEClient(
            token=setting("TME_API_TOKEN"),
            secret=setting("TME_API_SECRET"),
            country=setting("TME_COUNTRY") or "DE",
            currency=setting("TME_CURRENCY") or "EUR",
        )
    raise ValueError(f"Unknown provider: {source}")


def is_ready(plugin, source: str) -> bool:
    """True if the source is enabled and its keys are entered."""
    return bool(plugin.get_setting(f"{source.upper()}_ENABLED")) and all(
        plugin.get_setting(key) for key in _KEYS[source]
    )


def search_all(plugin, source: str, term: str) -> List[PartData]:
    """
    Return all hits of one source, which can be different parts.

    An error is raised without the keys, so that it can be shown to the user.
    """
    try:
        return create_client(plugin, source).search(term)
    except Exception as e:
        message = _without_keys(plugin, str(e) or type(e).__name__)
        logger.warning(f"Search for {term} at {source} failed: {message}")
        raise ApiError(message) from None


def search_sources(plugin, mpn: str) -> SourceResults:
    """Ask every enabled source for the MPN. Disabled ones are not in the result."""
    results: SourceResults = {}
    for source in SOURCES:
        if not plugin.get_setting(f"{source.upper()}_ENABLED"):
            continue
        try:
            results[source] = create_client(plugin, source).search_by_mpn(mpn) or None
        except Exception as e:
            results[source] = _without_keys(plugin, str(e) or type(e).__name__)
            logger.warning(f"Search for {mpn} at {source} failed: {results[source]}")
    return results


def get_priority(plugin) -> List[str]:
    """Return the sources, the one whose data is preferred first."""
    priority = plugin.get_setting("API_PRIORITY") or "mouser,digikey,element14,tme,lcsc"
    return [source.strip() for source in priority.split(",")]


def found_parts(results: SourceResults) -> List[PartData]:
    """Return the parts among the answers of the sources."""
    return [
        result for result in results.values() if result and not isinstance(result, str)
    ]


def find_part(plugin, mpn: str) -> Tuple[Optional[PartData], SourceResults]:
    """
    Search the MPN and merge what the sources found.

    A source that found another part is not merged. It gets an error instead of the
    data, so that nothing of the other part is shown or saved.
    """
    results = search_sources(plugin, mpn)
    priority_order = get_priority(plugin)
    same, others = split_by_part(found_parts(results), mpn, priority_order)
    for other in others:
        results[other.source] = f"found another part: {other.mpn}"
    return merge_part_data(same, priority_order), results


def match_category(plugin, distributor_category: str) -> Optional[dict]:
    """Return the InvenTree category for the one of the distributor, if it has one."""
    if not distributor_category:
        return None
    category_id, path, score = fuzzy_match_category(
        distributor_category,
        plugin.get_setting("FUZZY_THRESHOLD") or 65,
        plugin.get_setting("DEFAULT_CATEGORY") or "",
        user_synonyms=mapping_store.load(mapping_store.CATEGORY_SYNONYMS),
        learned_mappings=mapping_store.load(mapping_store.LEARNED_CATEGORIES),
    )
    return {
        "id": category_id,
        "path": path,
        "score": score,
        # The editor sends it back on save, so that a correction can be learned
        "distributor_category": distributor_category,
    }


def _without_keys(plugin, message: str) -> str:
    """Remove the keys of the distributors, which can be part of a URL."""
    for name, setting in plugin.SETTINGS.items():
        key = plugin.get_setting(name) if setting.get("protected") else ""
        if key:
            message = message.replace(str(key), "***")
    return message
