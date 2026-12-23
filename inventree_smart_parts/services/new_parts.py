"""
Completes parts that were created without a manufacturer part, for example with
InvenTree's "Import from File".

InvenTree does not tell where a new part comes from, so this looks at every new part
that SmartParts did not create. Only an exact MPN of a single manufacturer is used.
Everything else stays as it is and is listed in Recent Activity.
"""

from contextlib import nullcontext

from ..api_clients.base import ApiError, PartData
from . import category_learning, category_parameters
from .activity_logger import log_activity
from .data_merger import merge_part_data
from .part_creator import create_part_from_data
from .part_search import get_priority, match_category, search_everywhere

KEY = "smartparts"

# Shorter ones, or some without a digit, are names such as "M3" or "Housing"
MIN_LENGTH = 4


def complete_new(plugin, part_id: int) -> None:
    """Handle a part that was created anywhere. Runs in the background worker."""
    from part.models import Part

    if not plugin.get_setting("COMPLETE_NEW_PARTS"):
        return
    part = Part.objects.filter(pk=part_id).select_related("category").first()
    if not part or not _is_candidate(part):
        return

    user = part.creation_user
    try:
        data = _find(plugin, part)
        with _acting_as(user):
            message = _complete(plugin, part, data, user)
    except (LookupError, ApiError) as e:
        log_activity("WARNING", f"Part not completed: {part.name}", e, user, "Event")
    else:
        log_activity("INFO", f"Part completed: {part.name}", message, user, "Event")


def _is_candidate(part) -> bool:
    return (
        part.purchaseable
        and not part.is_template
        and not part.assembly
        and not part.virtual
        # SmartParts notes something on each part that it creates
        and KEY not in (part.metadata or {})
        and not part.manufacturer_parts.exists()
        and not part.supplier_parts.exists()
    )


def _find(plugin, part) -> PartData:
    """Return the data of the distributors, or raise a LookupError with the reason."""
    from company.models import ManufacturerPart

    mpns = dict.fromkeys(text.strip() for text in (part.name, part.IPN or ""))
    mpns = [
        mpn
        for mpn in mpns
        if len(mpn) >= MIN_LENGTH and any(char.isdigit() for char in mpn)
    ]
    if not mpns:
        raise LookupError("Neither its name nor its IPN looks like an MPN")

    for mpn in mpns:
        found = [
            offers
            for offers in search_everywhere(plugin, mpn)
            if offers[0].mpn.strip().lower() == mpn.lower()
        ]
        if len(found) > 1:
            names = ", ".join(offers[0].manufacturer for offers in found)
            raise LookupError(f"Several manufacturers have {mpn}: {names}")
        if not found:
            continue
        other = ManufacturerPart.objects.filter(MPN__iexact=mpn).first()
        if other:
            raise LookupError(f"{other.part.name} (ID {other.part.pk}) has this MPN")
        return merge_part_data(found[0], get_priority(plugin))
    raise LookupError(f"No distributor has exactly {' or '.join(mpns)}")


def _complete(plugin, part, data: PartData, user) -> str:
    from part.models import Part

    category_id = part.category_id
    if not category_id:
        category_id = (match_category(plugin, data.category) or {}).get("id")
    result = create_part_from_data(
        data,
        category_id=category_id,
        update_existing=True,
        existing_part_id=part.pk,
        user=user,
    )
    if not result.success:
        raise LookupError(result.message)

    # As for the parts that SmartParts creates, for when this one is moved
    part = Part.objects.get(pk=part.pk)
    category_learning.remember(part, data.category)
    category_parameters.remember(part, data.parameters)
    # Not part.save(), which would only start more events
    Part.objects.filter(pk=part.pk).update(metadata=part.metadata)
    return result.message


def _acting_as(user):
    """Record the user in InvenTree's audit log, which exists since 1.7."""
    try:
        from auditlog.context import set_actor
    except ImportError:
        return nullcontext()
    return set_actor(user)
