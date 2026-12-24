"""Finds what is missing or wrong on a part that is already in InvenTree."""

from . import order_check
from .duplicate_checker import strip_suffixes
from .part_creator import is_useless_value
from .part_search import default_category_id


def check(plugin, part) -> dict:
    """Return the part with a list of problems, each with a kind and a text."""
    from ..core import get_resolved_category_templates

    parameters = _parameters(part)
    wanted = get_resolved_category_templates(part.category)
    have = {item.template_id for item in parameters if not is_useless_value(item.data)}
    missing = sorted(
        name for name, link in wanted.items() if link.template_id not in have
    )

    problems = []

    def add(kind, text):
        problems.append({"kind": kind, "text": text})

    if not part.category:
        add("no_category", "The part has no category")
    elif part.category_id == default_category_id(plugin):
        add("default_category", f"The part is still in '{part.category.pathstring}'")
    if missing:
        add("missing_parameters", ", ".join(missing))
    for item in parameters:
        name, units = item.template.name, item.template.units
        if is_useless_value(item.data):
            add("empty_parameter", f"{name} is '{item.data}'")
        elif units and item.data_numeric is None:
            add("wrong_unit", f"{name} is '{item.data}', which is not in {units}")
    for other in _duplicates(part):
        add("possible_duplicate", f"Part {other.pk}: {other.name}")
    # A part that is only built needs no supplier
    if part.purchaseable and (reason := order_check._reason(part)):
        add("cannot_be_ordered", reason)

    return {
        "id": part.pk,
        "name": part.name,
        "description": part.description,
        "category": (
            {"id": part.category_id, "path": part.category.pathstring}
            if part.category
            else None
        ),
        "manufacturer_parts": [
            {"mpn": item.MPN, "manufacturer": getattr(item.manufacturer, "name", "")}
            for item in part.manufacturer_parts.select_related("manufacturer")
        ],
        "parameters": [
            {
                "name": item.template.name,
                "value": item.data,
                "template_units": item.template.units,
            }
            for item in parameters
        ],
        "problems": problems,
    }


def _parameters(part) -> list:
    from common.models import Parameter
    from django.contrib.contenttypes.models import ContentType

    return list(
        Parameter.objects.filter(
            model_type=ContentType.objects.get_for_model(part), model_id=part.pk
        )
        .select_related("template")
        .order_by("template__name")
    )


def _duplicates(part) -> list:
    """
    Return other parts with the same MPN, apart from packaging suffixes.

    Those of another manufacturer are different parts that someone has agreed to.
    """
    from company.models import ManufacturerPart
    from part.models import Part

    numbers = [item.MPN for item in part.manufacturer_parts.all()] or [part.name]
    found = set()
    for base in {strip_suffixes(number) for number in numbers if number}:
        found.update(
            pk
            for pk, mpn in ManufacturerPart.objects.filter(
                MPN__istartswith=base
            ).values_list("part", "MPN")
            if strip_suffixes(mpn) == base
        )
        found.update(
            Part.objects.filter(name__iexact=base).values_list("pk", flat=True)
        )
    names = _manufacturers(part)
    return [
        other
        for other in Part.objects.filter(pk__in=found - {part.pk}).order_by("pk")
        if not (names and (others := _manufacturers(other)))
        or any(
            order_check.same_manufacturer(name, other_name)
            for name in names
            for other_name in others
        )
    ]


def _manufacturers(part) -> list:
    items = part.manufacturer_parts.select_related("manufacturer")
    return [item.manufacturer.name for item in items if item.manufacturer]
