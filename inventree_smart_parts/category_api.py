"""REST API to check and correct how categories of the distributors are mapped."""

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission
from part.models import PartCategory
from users.permissions import check_user_role

from .api import _log
from .part_api import _plugin, _read, usable_category
from .services import category_review


class CorrectionRequest(serializers.Serializer):
    distributor_category = serializers.CharField(max_length=500)
    category = serializers.PrimaryKeyRelatedField(
        queryset=PartCategory.objects.all(), validators=[usable_category]
    )
    # Old parts are looked up at the distributors, which takes time
    parts = serializers.ListField(
        child=serializers.IntegerField(),
        default=list,
        max_length=category_review.MAX_PARTS,
    )


class CategoryMapping(APIView):
    """
    GET: the categories of the distributors whose mapping needs a look, with the parts
    that came from them. "?all=true" for all.

    POST {"distributor_category": "...", "category": 5, "parts": [1, 2]}: use this
    category from now on, and move these parts there.
    """

    role_required = "part_category"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = CorrectionRequest
    # A correction changes the mapping, it adds no category
    rolemap = {"POST": "change"}

    def get(self, request):
        _need(request, "view")
        rows = category_review.review(
            _plugin(), request.query_params.get("all", "").lower() == "true"
        )
        shown = {row["mapped_to"]["id"] for row in rows if row["mapped_to"]}
        shown |= {item["id"] for row in rows for item in row["candidates"]}
        return Response(
            {"mappings": rows, "parameters": category_review.parameters_of(shown)}
        )

    def post(self, request):
        options = _read(CorrectionRequest, request.data)
        if options["parts"]:
            _need(request, "change")
        name, category = options["distributor_category"], options["category"]
        try:
            moved, failed = category_review.correct(
                _plugin(), name, category, options["parts"]
            )
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        details = category.pathstring
        if moved:
            details += f", moved: {', '.join(part.name for part in moved)}"
        if failed:
            details += f", not moved: {', '.join(map(str, failed))}"
        _log(request, f"Category corrected: {name}", details)
        return Response(
            {
                "mapped_to": category.pathstring,
                "moved": [part.pk for part in moved],
                "not_moved": failed,
            }
        )


def _need(request, permission: str) -> None:
    if not check_user_role(request.user, "part", permission):
        raise PermissionDenied()
