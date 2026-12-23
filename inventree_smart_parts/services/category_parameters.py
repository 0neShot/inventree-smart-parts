"""
Adds the parameters of the new category when a part is moved in InvenTree.

At first a part only gets the parameters of the category it is created in. The other
values of the distributor are kept in the metadata of the part, for later.
"""

import logging
from typing import List, Optional

from ..api_clients.base import PartParameter
from .activity_logger import log_activity

logger = logging.getLogger("inventree_smart_parts.services.category")

KEY = "smartparts"
VALUES = "distributor_parameters"
# The category whose parameters the part already got
FILLED = "parameters_category"


def remember(part, parameters: List[PartParameter]) -> None:
    """Note all values of the distributor on a new part, before it is saved."""
    metadata = dict(part.metadata or {})
    metadata[KEY] = {
        **(metadata.get(KEY) or {}),
        VALUES: [
            [p.name, str(p.value), p.unit or ""] for p in parameters if not p.manual
        ],
        FILLED: part.category_id,
    }
    part.metadata = metadata


def fill_after_move(plugin, part_id: int) -> None:
    """
    Add the parameters that the category of the part has and the part does not.

    Runs in the background worker each time a part is saved, but does something only
    if the category is another one than last time.
    """
    from part.models import Part

    from ..core import get_resolved_category_templates
    from .part_search import default_category_id

    part = Part.objects.filter(pk=part_id).select_related("category").first()
    if not part or not part.category:
        return
    noted = (part.metadata or {}).get(KEY) or {}
    if VALUES in noted and noted.get(FILLED) == part.category_id:
        return
    templates = get_resolved_category_templates(part.category)

    if VALUES in noted:
        parameters = [PartParameter(*values) for values in noted[VALUES]]
    else:
        # Created before the values were kept
        if (
            not templates
            or part.category_id == default_category_id(plugin)
            or not _is_empty_import(part, noted)
        ):
            return
        parameters = _look_up(plugin, part)
        if parameters is None:
            return

    remember(part, parameters)
    # Not part.save(), which would call this again
    Part.objects.filter(pk=part.pk).update(metadata=part.metadata)
    added = _add(part, parameters, templates)
    if added:
        log_activity(
            "INFO",
            f"Parameters added: {part.name}",
            f"{', '.join(added)}, because it was moved to {part.category.pathstring}",
            None,
            "InvenTree",
        )


def _add(part, parameters: List[PartParameter], templates: dict) -> List[str]:
    """Add what is missing and return the names. Existing parameters are kept."""
    from .parameter_normalizer import filter_parameters_by_category
    from .part_creator import _create_parameters, is_useless_value

    before = _names(part)
    fitting = filter_parameters_by_category(
        [
            {"name": p.name, "value": p.value, "unit": p.unit}
            for p in parameters
            if not is_useless_value(p.value)
        ],
        templates,
    ).accepted_parameters
    # A value of the distributor comes first, then the default of the category. Like
    # InvenTree, no default if each part needs its own value (since InvenTree 1.7).
    values = [PartParameter(p["name"], p["value"], p.get("unit", "")) for p in fitting]
    values += [
        PartParameter(name, item.default_value, manual=True)
        for name, item in templates.items()
        if item.default_value and not getattr(item.template, "unique", 0)
    ]
    _create_parameters(part, values)
    return sorted(_names(part) - before)


def _names(part) -> set:
    return set(part.parameters_list.values_list("template__name", flat=True))


def _is_empty_import(part, noted: dict) -> bool:
    """Whether SmartParts created the part, and it has no parameters."""
    from django.contrib.contenttypes.models import ContentType

    from common.models import Note

    if part.parameters_list.exists():
        return False
    return (
        bool(noted)
        or Note.objects.filter(
            model_type=ContentType.objects.get_for_model(part),
            model_id=part.pk,
            title="SmartParts",
        ).exists()
    )


def _look_up(plugin, part) -> Optional[List[PartParameter]]:
    """Ask the distributors for the values. None means to try again next time."""
    from .order_check import same_manufacturer
    from .part_search import find_part

    item = part.manufacturer_parts.exclude(MPN=None).exclude(MPN="").first()
    if not item:
        return []
    data, sources, _ = find_part(plugin, item.MPN)
    if data and same_manufacturer(data.manufacturer, item.manufacturer.name):
        return data.parameters
    if any(isinstance(answer, str) for answer in sources.values()):
        logger.warning(f"No parameters for {part.name}, a distributor failed")
        return None
    return []
