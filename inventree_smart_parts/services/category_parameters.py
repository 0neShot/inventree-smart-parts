"""
Exchanges the parameters of the category when a part is moved in InvenTree.

At first a part only gets the parameters of the category it is created in. The other
values of the distributor are kept in the metadata of the part, for later.
"""

import logging
from typing import List, Optional

from django.core.exceptions import ValidationError

from ..api_clients.base import PartParameter
from .activity_logger import log_activity
from .creator import acting_as, moved_by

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
    Add the parameters that the category of the part has and the part does not, and
    remove those of the category before, unless the user changed them.

    Runs in the background worker each time a part is saved, but does something only
    if the category is another one than last time.
    """
    from part.models import Part, PartCategory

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
    before = PartCategory.objects.filter(pk=noted.get(FILLED)).first()
    user = moved_by(part)
    with acting_as(user):
        removed = _remove(
            part,
            parameters,
            get_resolved_category_templates(before),
            templates,
            plugin.get_setting("LIMIT_PARAMETERS_TO_CATEGORY"),
        )
        added = _add(part, parameters, templates, user)
    for action, names in (("removed", removed), ("added", added)):
        if names:
            log_activity(
                "INFO",
                f"Parameters {action}: {part.name}",
                f"{', '.join(names)}, because it was moved to "
                f"{part.category.pathstring}",
                user,
                "InvenTree",
            )


def _remove(part, parameters, old: dict, new: dict, limited: bool) -> List[str]:
    """
    Remove what only the category before asked for, and return the names.

    A parameter goes only if it still has the value of the distributor or the default
    of the category. Everything else comes from the user.
    """
    from .parameter_normalizer import is_stored, normalize_parameter

    values = {p.name: p for p in _fitting(parameters, old)}
    removed = []
    for item in part.parameters_list.select_related("template"):
        name = item.template.name
        if name not in old:
            continue
        default = old[name].default_value
        if not item.data.strip():
            goes = name not in new
        elif name in values:
            value = normalize_parameter(name, values[name].value, values[name].unit)
            unchanged = is_stored(
                item.data, item.template.units, value.value, value.unit
            )
            # Without the limit a part has all values, whatever its category is
            goes = unchanged and limited and name not in new
        else:
            goes = item.data == default and (
                name not in new or new[name].default_value not in ("", default)
            )
        if goes:
            try:
                item.delete()
            except ValidationError:  # The part is locked
                continue
            removed.append(name)
    return sorted(removed)


def _fitting(parameters: List[PartParameter], templates: dict) -> List[PartParameter]:
    """Return the values that the templates ask for, with the names of these."""
    from .parameter_normalizer import filter_parameters_by_category
    from .part_creator import is_useless_value

    accepted = filter_parameters_by_category(
        [
            {"name": p.name, "value": p.value, "unit": p.unit}
            for p in parameters
            if not is_useless_value(p.value)
        ],
        templates,
    ).accepted_parameters
    return [PartParameter(p["name"], p["value"], p.get("unit", "")) for p in accepted]


def _add(part, parameters: List[PartParameter], templates: dict, user) -> List[str]:
    """Add what is missing and return the names. Existing parameters are kept."""
    from .part_creator import _create_parameters

    before = _names(part)
    # A value of the distributor comes first, then the default of the category. Like
    # InvenTree, no default if each part needs its own value (since InvenTree 1.7).
    values = _fitting(parameters, templates) + [
        PartParameter(name, item.default_value, manual=True)
        for name, item in templates.items()
        if item.default_value and not getattr(item.template, "unique", 0)
    ]
    _create_parameters(part, values, user=user)
    return sorted(_names(part) - before)


def _names(part) -> set:
    """Return the names of the parameters that have a value."""
    return {
        item.template.name
        for item in part.parameters_list.select_related("template")
        if item.data.strip()
    }


def _is_empty_import(part, noted: dict) -> bool:
    """Whether SmartParts created the part, and it has no parameters."""
    from django.contrib.contenttypes.models import ContentType

    from common.models import Note

    if _names(part):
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

    items = part.manufacturer_parts.exclude(MPN=None).exclude(MPN="")
    item = items.exclude(manufacturer=None).first()
    if not item:
        return []
    data, sources, _ = find_part(plugin, item.MPN, item.manufacturer.name)
    if data and same_manufacturer(data.manufacturer, item.manufacturer.name):
        return data.parameters
    if any(isinstance(answer, str) for answer in sources.values()):
        logger.warning(f"No parameters for {part.name}, a distributor failed")
        return None
    return []
