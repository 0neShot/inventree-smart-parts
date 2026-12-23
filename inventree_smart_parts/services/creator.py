"""
Creator
=======
Records which user created something through SmartParts.
"""


def created_by(user) -> str:
    """Return the text that marks what SmartParts created."""
    if user is None:
        return "Created with SmartParts"
    return f"Created with SmartParts by {user.get_full_name() or user.username}"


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
