"""The lists that administrators correct by hand, one entry at a time."""

from . import mapping_store
from .category_mapper import get_category_tree, normalize_path
from .parameter_normalizer import PARAMETER_MAP, sanitize_parameter_name

CATEGORIES = "categories"
SYNONYMS = "synonyms"
PARAMETERS = "parameters"

_STORED_AS = {
    CATEGORIES: mapping_store.LEARNED_CATEGORIES,
    SYNONYMS: mapping_store.CATEGORY_SYNONYMS,
    PARAMETERS: mapping_store.LEARNED_PARAMETERS,
}
NAMES = tuple(_STORED_AS)

# What belongs to each list in the overview
_UNKNOWN = "unknown_parameters"
_PARTS = {
    CATEGORIES: (CATEGORIES, "category_choices"),
    SYNONYMS: (SYNONYMS,),
    PARAMETERS: (PARAMETERS, "parameter_choices"),
    _UNKNOWN: (_UNKNOWN, "parameter_choices"),
}
SHOWN = tuple(_PARTS)


def overview(only: str = "") -> dict:
    """Return all lists or one of SHOWN, and what can be chosen in them."""
    from common.models import ParameterTemplate

    tree = get_category_tree()
    # The search accepts the name of a category as well
    paths = {
        normalize_path(category[key]): category["full_path"]
        for key in ("name", "full_path")
        for category in tree
    }
    learned = mapping_store.load(mapping_store.LEARNED_CATEGORIES)
    templates = ParameterTemplate.objects.values_list("name", flat=True)
    unknown = mapping_store.load(mapping_store.UNKNOWN_PARAMETERS)
    lists = {
        CATEGORIES: [
            {
                **entry,
                "value": paths.get(normalize_path(entry["value"]), entry["value"]),
                "missing": normalize_path(entry["value"]) not in paths,
            }
            for entry in _entries(learned)
        ],
        SYNONYMS: _entries(mapping_store.load(mapping_store.CATEGORY_SYNONYMS)),
        PARAMETERS: _entries(mapping_store.load(mapping_store.LEARNED_PARAMETERS)),
        # The most frequent ones first
        _UNKNOWN: [
            {"name": name, "count": count}
            for name, count in sorted(
                unknown.items(), key=lambda item: (-item[1], item[0].lower())
            )
        ],
        "category_choices": sorted(
            category["full_path"] for category in tree if not category["structural"]
        ),
        "parameter_choices": sorted({*templates, *PARAMETER_MAP.values()}),
    }
    return {key: lists[key] for key in _PARTS[only]} if only else lists


def set_entry(list_name: str, name: str, value: str = "", ignored=False) -> None:
    """Add or change one entry. Raises ValueError if the value cannot be used."""
    if list_name == CATEGORIES:
        value = _usable_path(value)
    if list_name != PARAMETERS:
        _change(list_name, lambda entries: {**entries, name: value})
        return

    # Different spellings of a parameter are the same entry for the import
    rule = {"canonical_name": "" if ignored else value, "is_ignored": ignored}
    _change(PARAMETERS, lambda entries: {**_without(entries, name), name: rule})
    mapping_store.update(
        mapping_store.UNKNOWN_PARAMETERS, lambda entries: _without(entries, name)
    )


def remove_entry(list_name: str, name: str) -> None:
    """Remove one entry. Raises ValueError if there is none."""

    def remove(entries: dict) -> dict:
        if name not in entries:
            raise ValueError(f"There is no entry '{name}'")
        return {key: entries[key] for key in entries if key != name}

    _change(list_name, remove)


def _change(list_name: str, change) -> None:
    mapping_store.update(_STORED_AS[list_name], change)


def _without(entries: dict, parameter: str) -> dict:
    same = sanitize_parameter_name(parameter)
    return {
        name: value
        for name, value in entries.items()
        if sanitize_parameter_name(name) != same
    }


def _entries(stored: dict) -> list:
    entries = []
    for name, value in sorted(stored.items(), key=lambda item: item[0].lower()):
        # Parameters are stored as an object, older ones as text
        rule = value if isinstance(value, dict) else {"canonical_name": value}
        entries.append(
            {
                "name": name,
                "value": str(rule.get("canonical_name") or ""),
                "ignored": bool(rule.get("is_ignored")),
            }
        )
    return entries


def _usable_path(path: str) -> str:
    wanted = normalize_path(path)
    for category in get_category_tree():
        if normalize_path(category["full_path"]) == wanted:
            if category["structural"]:
                raise ValueError(f"'{path}' is structural and cannot hold parts")
            return category["full_path"]
    raise ValueError(f"There is no category '{path}'")
