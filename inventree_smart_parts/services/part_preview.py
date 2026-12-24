"""
Shows what an import would create, before anything is created.

An import through MCP needs the code from this preview. So a language model cannot
import a part that it has not looked up, and the part that was shown is the one that
is imported.
"""

import json
from typing import List, Optional, Tuple

from django.core import signing

from .duplicate_checker import check_duplicate
from .parameter_normalizer import (
    filter_parameters_by_category,
    is_parameter_ignored,
    load_learned_parameters,
    normalize_parameter_list,
)
from .part_creator import is_useless_value
from .part_search import find_part, match_category

# How long the code of a preview can be used
CODE_SECONDS = 60 * 60


def preview(plugin, mpn: str, manufacturer: str = "", category=None) -> dict:
    """
    Search the distributors and return what an import would create.

    Args:
        category: The PartCategory for the part, if it is not to be found by itself
    """
    from part.models import Part

    merged, sources, similar = find_part(plugin, mpn, manufacturer)
    errors = {name: text for name, text in sources.items() if isinstance(text, str)}
    if not merged:
        return {
            "found": False,
            "candidates": [_candidate(offers) for offers in similar],
            "errors": errors,
        }

    duplicate = check_duplicate(merged.mpn, merged.manufacturer)
    existing = Part.objects.filter(pk=duplicate.existing_part_id).first()
    if not category and existing and not duplicate.other_manufacturer:
        category = existing.category
    found_category = _category(plugin, merged, category)
    kept, dropped = choose_parameters(
        plugin,
        [{"name": p.name, "value": p.value, "unit": p.unit} for p in merged.parameters],
        found_category["id"],
    )
    return {
        "found": True,
        "mpn": merged.mpn,
        "manufacturer": merged.manufacturer,
        "description": merged.description,
        "package": merged.package,
        "datasheet_url": merged.datasheet_url,
        "category": found_category,
        "existing_part": (
            {
                "id": existing.pk,
                "name": existing.name,
                "mpn": duplicate.existing_mpn,
                "manufacturer": duplicate.existing_manufacturer,
                "other_manufacturer": duplicate.other_manufacturer,
                "match": duplicate.match_type,
            }
            if existing
            else None
        ),
        "parameters": [
            {key: p[key] for key in ("name", "value", "unit")} for p in kept
        ],
        "dropped_parameters": dropped,
        "offers": merged.raw_data.get("supplier_data", []),
        "errors": errors,
    }


def choose_parameters(
    plugin, parameters: List[dict], category_id: Optional[int]
) -> Tuple[List[dict], List[dict]]:
    """Return the parameters that an import saves, and those that it leaves out."""
    learned = load_learned_parameters()
    parameters = normalize_parameter_list(
        [
            p
            for p in parameters
            if not is_useless_value(p["value"])
            and not is_parameter_ignored(p["name"], learned)
        ]
    )
    if category_id is None or not plugin.get_setting("LIMIT_PARAMETERS_TO_CATEGORY"):
        return parameters, []

    from ..core import get_resolved_category_templates

    result = filter_parameters_by_category(
        parameters, get_resolved_category_templates(category_id)
    )
    return result.accepted_parameters, result.dropped_parameters


def sign(user, mpn: str, manufacturer: str, category_id: int) -> str:
    """Return the code that allows this user to import this part."""
    signed = _signer().sign(_content(user, mpn, manufacturer, category_id))
    return ":".join(signed.rsplit(":", 2)[1:])


def is_signed(code: str, user, mpn: str, manufacturer: str, category_id: int) -> bool:
    """Tell if the code is from a preview of this part and not too old."""
    content = _content(user, mpn, manufacturer, category_id)
    try:
        _signer().unsign(f"{content}:{code}", max_age=CODE_SECONDS)
    except signing.BadSignature:
        return False
    return True


def _signer():
    return signing.TimestampSigner(salt="smartparts.part_preview")


def _content(user, *values) -> str:
    return json.dumps([user.pk, *values])


def _category(plugin, merged, chosen) -> dict:
    """Return the category for the part. It is only certain if it was not guessed."""
    match = match_category(plugin, merged.category) or {}
    certain = bool(chosen or match.get("score"))
    return {
        "id": chosen.pk if chosen else match.get("id"),
        "path": chosen.pathstring if chosen else match.get("path", ""),
        "certain": certain,
        "candidates": [] if certain else match.get("candidates", []),
        "distributor_category": merged.category,
    }


def _candidate(offers) -> dict:
    return {
        "mpn": offers[0].mpn,
        "manufacturer": offers[0].manufacturer,
        "description": next((o.description for o in offers if o.description), ""),
        "suppliers": [offer.supplier_name for offer in offers],
    }
