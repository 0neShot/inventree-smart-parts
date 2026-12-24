"""
Part Search
===========
Asks the distributors for a part and finds the category for it. The import dialog,
the API and the background jobs all use this, so that they find the same.
"""

import logging
import threading
from concurrent.futures import Executor, ThreadPoolExecutor
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple, Union

from ..api_clients.base import ApiError, BaseApiClient, PartData
from . import api_usage, mapping_store
from .category_mapper import find_category, get_default_category
from .data_merger import merge_part_data, split_by_part
from .order_check import same_manufacturer

logger = logging.getLogger("inventree_smart_parts.services.search")

SOURCES = ("mouser", "digikey", "lcsc", "element14", "tme")

# As the clients name the suppliers
NAMES = {
    "mouser": "Mouser",
    "digikey": "DigiKey",
    "lcsc": "LCSC",
    "element14": "Farnell / element14",
    "tme": "TME",
}

# Settings without which a source cannot be searched
_KEYS = {
    "mouser": ("MOUSER_API_KEY",),
    "digikey": ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET"),
    "lcsc": (),
    "element14": ("ELEMENT14_API_KEY",),
    "tme": ("TME_API_TOKEN", "TME_API_SECRET"),
}

# Instead of the data of a source that has a different part, see find_part
OTHER_PART = "found another part"

# The client of each source with the options it was created with
_clients: Dict[str, Tuple[Tuple[type, dict], BaseApiClient]] = {}
_clients_lock = threading.Lock()

# What each source answered: the part, None if it has none, or an error message
SourceResults = Dict[str, Union[PartData, None, str]]


class SearchResult(NamedTuple):
    part: Optional[PartData]  # merged from all sources, None without an exact match
    sources: SourceResults
    similar: List[List[PartData]]  # parts to choose from, each with its offers


def create_client(plugin, source: str) -> BaseApiClient:
    """Return a new client for one of SOURCES with the settings of the plugin."""
    client_class, options = _client_options(plugin, source)
    return client_class(**options)


def _shared_client(plugin, source: str) -> BaseApiClient:
    """
    Return the client that all searches use while the settings stay the same.

    So they share its login, and together they keep to the limit of the distributor.
    """
    wanted = _client_options(plugin, source)
    with _clients_lock:
        used, client = _clients.get(source, (None, None))
        if used != wanted:
            client_class, options = wanted
            client = client_class(**options)
            _clients[source] = (wanted, client)
        return client


def _client_options(plugin, source: str) -> Tuple[type, dict]:
    from common.currency import currency_code_default

    from .. import api_clients

    setting = plugin.get_setting
    if source == "mouser":
        return api_clients.MouserClient, {"api_key": setting("MOUSER_API_KEY")}
    if source == "digikey":
        return api_clients.DigiKeyClient, {
            "client_id": setting("DIGIKEY_CLIENT_ID"),
            "client_secret": setting("DIGIKEY_CLIENT_SECRET"),
            "currency": currency_code_default(),
        }
    if source == "lcsc":
        return api_clients.LCSCClient, {}
    if source == "element14":
        return api_clients.Element14Client, {
            "api_key": setting("ELEMENT14_API_KEY"),
            "store_name": setting("ELEMENT14_STORE") or "uk.farnell.com",
        }
    if source == "tme":
        return api_clients.TMEClient, {
            "token": setting("TME_API_TOKEN"),
            "secret": setting("TME_API_SECRET"),
            "country": setting("TME_COUNTRY") or "DE",
            "currency": setting("TME_CURRENCY") or "EUR",
        }
    raise ValueError(f"Unknown provider: {source}")


def is_ready(plugin, source: str) -> bool:
    """True if the source is enabled and its keys are entered."""
    return bool(plugin.get_setting(f"{source.upper()}_ENABLED")) and all(
        plugin.get_setting(key) for key in _KEYS[source]
    )


def failures(plugin, errors: Dict[str, str]) -> Dict[str, str]:
    """Return the errors of a search that are worth a second try."""
    return {
        source: message
        for source, message in errors.items()
        if is_ready(plugin, source) and not message.startswith(OTHER_PART)
    }


def search_all(plugin, source: str, term: str) -> List[PartData]:
    """
    Return all hits of one source, which can be different parts.

    An error is raised without the keys, so that it can be shown to the user.
    """
    answer = _search_all_at(plugin, [source], term)[source]
    if isinstance(answer, str):
        raise ApiError(answer)
    return answer


def search_everywhere(plugin, term: str) -> List[List[PartData]]:
    """
    Return the hits of all sources that are ready, those for the same part together.

    An error is only raised if every source fails.
    """
    sources = [source for source in SOURCES if is_ready(plugin, source)]
    hits, errors = [], []
    for source, answer in _search_all_at(plugin, sources, term).items():
        if isinstance(answer, str):
            errors.append(f"{source}: {answer}")
        else:
            hits += answer
    if errors and len(errors) == len(sources):
        raise ApiError(", ".join(errors))
    return group_by_part(hits, term, get_priority(plugin))


def search_sources(plugin, mpn: str, manufacturer: str = "") -> SourceResults:
    """
    Ask every enabled source for the MPN. Disabled ones are not in the result.

    With a manufacturer, only its part counts.
    """
    with ThreadPoolExecutor(len(SOURCES)) as pool:
        return start_search(plugin, mpn, pool, manufacturer)()


def start_search(
    plugin, mpn: str, pool: Executor, manufacturer: str = ""
) -> Callable[[], SourceResults]:
    """Start search_sources and return a function that waits for its result."""
    if not manufacturer:
        return _start(plugin, _enabled(plugin), "search_by_mpn", mpn, pool)

    def choose(hits: List[PartData]) -> Optional[PartData]:
        for hit in hits:
            if hit.is_exactly(mpn) and same_manufacturer(
                hit.manufacturer, manufacturer
            ):
                return hit
        return None

    wait = _start(plugin, _enabled(plugin), "search", mpn, pool)
    return lambda: {
        source: answer if isinstance(answer, str) else choose(answer)
        for source, answer in wait().items()
    }


def _enabled(plugin) -> List[str]:
    return [s for s in SOURCES if plugin.get_setting(f"{s.upper()}_ENABLED")]


def _search_all_at(
    plugin, sources: List[str], term: str
) -> Dict[str, Union[List[PartData], str]]:
    """Return all hits of each source, or its error message."""
    with ThreadPoolExecutor(len(SOURCES)) as pool:
        return _start(plugin, sources, "search", term, pool)()


def _start(plugin, sources: List[str], method: str, term: str, pool: Executor):
    """
    Ask the sources at the same time and return a function that waits for the answers.

    The threads only talk to the distributors. Everything that needs the database,
    such as the settings, stays in the thread of the caller.
    """
    started = {
        source: pool.submit(getattr(_shared_client(plugin, source), method), term)
        for source in sources
    }

    def wait():
        answers = {}
        for source, future in started.items():
            try:
                answers[source] = future.result()
            except Exception as e:
                message = _without_keys(plugin, str(e) or type(e).__name__)
                logger.warning(f"Search for {term} at {source} failed: {message}")
                answers[source] = message
        api_usage.save(plugin)
        return answers

    return wait


def get_priority(plugin) -> List[str]:
    """Return the sources, the one whose data is preferred first."""
    priority = plugin.get_setting("API_PRIORITY") or "mouser,digikey,element14,tme,lcsc"
    return [source.strip() for source in priority.split(",")]


def found_parts(results: SourceResults) -> List[PartData]:
    """Return the parts among the answers of the sources."""
    return [
        result for result in results.values() if result and not isinstance(result, str)
    ]


def find_part(
    plugin,
    mpn: str,
    manufacturer: str = "",
    started: Optional[Callable[[], SourceResults]] = None,
) -> SearchResult:
    """
    Search the MPN or order number and merge what the sources found.

    Only an exact match is used. If there is none, the result has the similar parts
    instead, and someone has to choose one. The same if the sources found the MPN at
    different manufacturers, such as 1N4148. The choice is searched with its MPN and
    manufacturer.

    A source that found another part is not merged. It gets an error instead of the
    data, so that nothing of the other part is shown or saved.

    With the result of start_search for the same arguments, nothing is searched again.
    """
    results = started() if started else search_sources(plugin, mpn, manufacturer)
    parts = found_parts(results)
    priority_order = get_priority(plugin)

    is_exact = any(part.is_exactly(mpn) for part in parts)
    if is_exact:
        same, others = split_by_part(parts, mpn, priority_order)
        if manufacturer or _is_one_manufacturer(same):
            for other in others:
                results[other.source] = f"{OTHER_PART}: {other.mpn}"
            return SearchResult(merge_part_data(same, priority_order), results, [])

    hits = []
    # Those that failed would fail again
    working = [s for s, answer in results.items() if not isinstance(answer, str)]
    for source, answer in _search_all_at(plugin, working, mpn).items():
        failed = isinstance(answer, str)
        results[source] = answer if failed else None
        hits += [] if failed else answer
    similar = group_by_part(hits, mpn, priority_order)
    if is_exact:
        # The MPN is right, only its manufacturer is open
        similar = _exact(similar, mpn)
    return SearchResult(None, results, similar)


def describe_similar(
    similar: List[List[PartData]], mpn: str, manufacturer: str = ""
) -> str:
    """Say why none of the similar parts was taken, and what is needed to choose."""
    if exact := _exact(similar, mpn):
        names = dict.fromkeys(offers[0].manufacturer for offers in exact)
        reason = f"{mpn} is made by {', '.join(filter(None, names))}"
        if manufacturer:
            return f"{reason}, but not by {manufacturer}"
        return f"{reason}. Please name the manufacturer"
    mpns = list(dict.fromkeys(offers[0].mpn for offers in similar))
    names = ", ".join(mpns[:5]) + (", ..." if len(mpns) > 5 else "")
    return f"No exact match, please enter the full MPN. Similar: {names}"


def _exact(groups: List[List[PartData]], mpn: str) -> List[List[PartData]]:
    return [
        offers for offers in groups if any(offer.is_exactly(mpn) for offer in offers)
    ]


def _is_one_manufacturer(parts: List[PartData]) -> bool:
    """Whether the parts with the same MPN are the same, if their makers are known."""
    first, *others = [part.manufacturer for part in parts if part.manufacturer] or [""]
    return all(
        other.lower() == first.lower() or same_manufacturer(first, other)
        for other in others
    )


def group_by_part(
    hits: List[PartData], term: str, priority_order: List[str]
) -> List[List[PartData]]:
    """
    Return the hits that contain the term, those for the same part together.

    Distributors also return parts that have nothing to do with the term.
    """

    def plain(number) -> str:
        return "".join(c for c in str(number or "").lower() if c.isalnum())

    def rank(hit: PartData) -> int:
        known = hit.source in priority_order
        return priority_order.index(hit.source) if known else len(priority_order)

    wanted = plain(term)
    groups: List[List[PartData]] = []
    for hit in sorted(hits, key=rank):
        numbers = (hit.mpn, hit.supplier_sku)
        if not wanted or not hit.mpn or not any(wanted in plain(n) for n in numbers):
            continue
        for group in groups:
            first = group[0]
            if first.mpn.lower() == hit.mpn.lower() and (
                first.manufacturer.lower() == hit.manufacturer.lower()
                or same_manufacturer(first.manufacturer, hit.manufacturer)
            ):
                group.append(hit)
                break
        else:
            groups.append([hit])
    return sorted(
        groups,
        key=lambda group: (
            not plain(group[0].mpn).startswith(wanted),
            group[0].mpn.lower(),
        ),
    )


def match_category(plugin, distributor_category: str) -> Optional[dict]:
    """
    Return the InvenTree category for the one of the distributor, if it has one.

    If none fits or several fit equally well, it is the default category. The ones
    to choose from are the candidates then.
    """
    if not distributor_category:
        return None
    threshold = plugin.get_setting("FUZZY_THRESHOLD")
    match = find_category(
        distributor_category,
        45 if threshold in (None, "") else int(threshold),
        synonyms=mapping_store.load(mapping_store.CATEGORY_SYNONYMS),
        learned=mapping_store.load(mapping_store.LEARNED_CATEGORIES),
    )
    if match.id is None:
        match.id, match.path = get_default_category(
            plugin.get_setting("DEFAULT_CATEGORY") or ""
        )
        match.score = 0
    return {
        "id": match.id,
        "path": match.path,
        "score": match.score,
        "candidates": match.candidates,
        "distributor_category": distributor_category,
    }


def describe_choice(category: Optional[dict]) -> str:
    """Name the categories to choose from, or nothing if the match is certain."""
    paths = [item["path"] for item in (category or {}).get("candidates", [])]
    if not paths:
        return ""
    return " or ".join(paths[:3]) + (", ..." if len(paths) > 3 else "")


def default_category_id(plugin) -> Optional[int]:
    """Return the category for parts whose category was not found, if it exists."""
    return get_default_category(plugin.get_setting("DEFAULT_CATEGORY") or "")[0]


def _without_keys(plugin, message: str) -> str:
    """Remove the keys of the distributors, which can be part of a URL."""
    for name, setting in plugin.SETTINGS.items():
        key = plugin.get_setting(name) if setting.get("protected") else ""
        if key:
            message = message.replace(str(key), "***")
    return message
