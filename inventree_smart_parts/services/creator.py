"""
Creator
=======
Records which user created something through SmartParts.
"""

from contextlib import nullcontext


def created_by(user) -> str:
    """Return the text that marks what SmartParts created."""
    if user is None:
        return "Created with SmartParts"
    return f"Created with SmartParts by {user.get_full_name() or user.username}"


def moved_by(part):
    """
    Return the user who gave the part its category, or None if that is not known.

    The worker has no current user. InvenTree has a history of parts since 1.7.
    """
    try:
        from audit.models import AuditLogEntry
    except ImportError:
        return None
    entry = (
        AuditLogEntry.objects.get_for_object(part)
        .filter(changes__has_key="category")
        .order_by("-pk")
        .first()
    )
    return entry.actor if entry else None


def acting_as(user):
    """Record the user in InvenTree's history, which exists since 1.7."""
    try:
        from auditlog.context import set_actor
    except ImportError:
        return nullcontext()
    return set_actor(user)


def add_creation_note(part, user) -> None:
    """Add a note to the part that says who created it."""
    from django.contrib.contenttypes.models import ContentType
    from django.utils.html import escape

    from common.models import Note

    Note(
        model_type=ContentType.objects.get_for_model(part),
        model_id=part.pk,
        title="SmartParts",
        content=f"<p>{escape(created_by(user))}</p>",
    ).save(updated_by=user)
