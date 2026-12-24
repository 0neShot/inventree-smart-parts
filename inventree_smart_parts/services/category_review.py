"""
Shows where the parts of each distributor category went, and corrects the mapping.

Only parts are known that carry the note from category_learning, which every import
writes. Older parts are not listed.
"""

from collections import defaultdict

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import transaction

from . import category_learning, category_parameters, mapping_store
from .category_mapper import get_category_tree, learn_category_mapping
from .part_search import default_category_id, match_category

NOTE = f"{category_learning.KEY}__{category_learning.IMPORTED}"

# Parts named for each category of a distributor
MAX_PARTS = 20


def review(plugin, everything: bool = False) -> list:
    """
    List the categories of the distributors that need a look, or all of them.

    That is if no category is certain, or if parts are in another one than the
    mapping says today.
    """
    default = default_category_id(plugin)
    learned = mapping_store.load(mapping_store.LEARNED_CATEGORIES)
    tree = {item["id"]: item["full_path"] for item in get_category_tree()}
    parts = defaultdict(list)
    for part in _imported_parts():
        name = part.metadata[category_learning.KEY][category_learning.IMPORTED]["name"]
        parts[name].append(part)

    rows = []
    for name in sorted({*parts, *learned}):
        match = match_category(plugin, name) or {}
        certain = bool(match.get("score"))
        wrong = [
            part
            for part in parts[name]
            if part.category_id in (None, default)
            or (certain and part.category_id != match["id"])
        ]
        if not (everything or wrong or (parts[name] and not certain)):
            continue
        rows.append(
            {
                "distributor_category": name,
                "mapped_to": (
                    {"id": match["id"], "path": match["path"]} if certain else None
                ),
                "candidates": match.get("candidates", []),
                "learned": name in learned,
                "parts": len(parts[name]),
                "parts_elsewhere": len(wrong),
                "examples": [
                    {
                        "id": part.pk,
                        "name": part.name,
                        "description": part.description,
                        "category": tree.get(part.category_id, ""),
                    }
                    for part in (wrong or parts[name])[:MAX_PARTS]
                ],
            }
        )
    return rows


def parameters_of(categories) -> dict:
    """Return {path: names of the parameters} for the categories with these IDs."""
    from part.models import PartCategory

    from ..core import get_resolved_category_templates

    return {
        category.pathstring: sorted(get_resolved_category_templates(category))
        for category in PartCategory.objects.filter(pk__in=categories)
    }


def correct(plugin, distributor_category: str, category, part_ids: list) -> tuple:
    """
    Use the category for this one of a distributor from now on, and move the parts.

    Returns the moved parts, and {id: reason} for those that could not be moved.
    Raises a ValueError if a part did not come from this distributor category.
    """
    parts = _imported_parts().filter(
        **{f"metadata__{NOTE}__name": distributor_category}
    )
    known = set(parts.filter(pk__in=part_ids).values_list("pk", flat=True))
    if unknown := set(part_ids) - known:
        raise ValueError(
            f"Not imported from '{distributor_category}': "
            f"{', '.join(map(str, sorted(unknown)))}"
        )
    if not learn_category_mapping(distributor_category, category.pathstring):
        raise ValueError("The mapping could not be saved")

    moved, failed = [], {}
    for part_id in sorted(known):
        # InvenTree always saves the whole part. So read each one just before it is
        # saved, or changes that others make meanwhile are lost. One transaction for
        # all would be no better: who edits a part would wait, and then move it back.
        try:
            # The worker must not see a moved part before it has its parameters
            with transaction.atomic():
                part = parts.select_for_update().get(pk=part_id)
                part.category = category
                # Moved on purpose, so there is nothing to learn from it anymore
                category_learning.remember(part, distributor_category)
                part.save()
                # The worker does this only if events are enabled
                category_parameters.fill_after_move(plugin, part.pk)
        except ObjectDoesNotExist:
            failed[part_id] = "Deleted or changed meanwhile"
        except ValidationError as e:
            failed[part_id] = " ".join(e.messages)
        else:
            moved.append(part)
    return moved, failed


def _imported_parts():
    from part.models import Part

    return Part.objects.filter(**{f"metadata__{NOTE}__isnull": False}).order_by("pk")
