"""
Learns the category mapping from parts that a user moves in InvenTree.

A part keeps in its metadata what the distributor called its category, and the
category it was created in. If it is in another one later, someone corrected it.
"""

from typing import Optional

from .activity_logger import log_activity
from .category_mapper import learn_category_mapping
from .creator import moved_by

KEY = "smartparts"
IMPORTED = "imported_category"


def remember(part, distributor_category: str) -> None:
    """Note the category of the distributor on a new part, before it is saved."""
    if distributor_category:
        _note(part, distributor_category)


def imported_category(part) -> Optional[dict]:
    """Return "name" and "id" of the category that the part was created with."""
    return ((part.metadata or {}).get(KEY) or {}).get(IMPORTED)


def learn_from_move(part_id: int, default_category_id: int = None) -> None:
    """
    Use the category of the part for the next ones, if the part was moved.

    Runs in the background worker each time a part is saved.
    """
    from part.models import Part

    part = Part.objects.filter(pk=part_id).select_related("category").first()
    noted = part and imported_category(part)
    if not noted or part.category_id in (None, noted["id"], default_category_id):
        return

    path = part.category.pathstring
    if not learn_category_mapping(noted["name"], path):
        return
    _note(part, noted["name"])
    # Not part.save(), which would call this again
    Part.objects.filter(pk=part.pk).update(metadata=part.metadata)
    log_activity(
        "INFO",
        f"Category learned: {noted['name']}",
        f"{path}, because {part.name} was moved there",
        moved_by(part),
        "InvenTree",
    )


def _note(part, distributor_category: str) -> None:
    metadata = dict(part.metadata or {})
    metadata[KEY] = {
        **(metadata.get(KEY) or {}),
        IMPORTED: {"name": distributor_category, "id": part.category_id},
    }
    part.metadata = metadata
