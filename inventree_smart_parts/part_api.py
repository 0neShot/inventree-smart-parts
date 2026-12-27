"""
REST API to look up, import and check parts, their values, and to receive stock.

Made for programs and for the MCP tools in mcp_tools.py. Like api.py, it uses the
views and permissions of InvenTree's own API.
"""

import csv

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission
from part.models import PartCategory

from .api import StrictBoolean, _log, _visible_part
from .services import part_check, part_preview, value_check


def usable_category(category) -> None:
    """Refuse a category that cannot hold parts."""
    if category.structural:
        raise ValidationError(
            f"'{category.pathstring}' is structural and cannot hold parts"
        )


class LookupRequest(serializers.Serializer):
    mpn = serializers.CharField(max_length=100)
    manufacturer = serializers.CharField(max_length=100, default="", allow_blank=True)
    category = serializers.PrimaryKeyRelatedField(
        queryset=PartCategory.objects.all(),
        default=None,
        allow_null=True,
        validators=[usable_category],
    )


class ImportRequest(LookupRequest):
    category = serializers.PrimaryKeyRelatedField(
        queryset=PartCategory.objects.all(), validators=[usable_category]
    )
    code = serializers.CharField()
    update_existing = StrictBoolean(default=False)
    separate_part = StrictBoolean(default=False)


class StockRequest(serializers.Serializer):
    # Not a FloatField, which also accepts "nan"
    quantity = serializers.DecimalField(max_digits=15, decimal_places=5)
    location = serializers.IntegerField(default=None, allow_null=True)
    batch = serializers.CharField(max_length=100, default="", allow_blank=True)

    def validate_quantity(self, quantity):
        if quantity <= 0:
            raise ValidationError("The quantity must be more than 0")
        return quantity


class PartLookup(APIView):
    """
    GET ?mpn=LM358&manufacturer=TI&category=5: what an import would create.

    Only an exact MPN or order number is used, otherwise "candidates" has similar
    parts. "code" is needed for the import. It is missing as long as the category is
    not certain. Then look the part up again with the category to use.
    """

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request):
        options = _read(LookupRequest, request.query_params)
        answer = part_preview.preview(
            _plugin(), options["mpn"], options["manufacturer"], options["category"]
        )
        answer["code"] = None
        if answer["found"] and answer["category"]["certain"]:
            answer["code"] = part_preview.sign(
                request.user,
                answer["mpn"],
                answer["manufacturer"],
                answer["category"]["id"],
            )
        return Response(answer)


class PartImport(APIView):
    """
    POST {"mpn", "manufacturer", "category", "code"}: import a part as looked up.

    A part that exists is never created again. With "update_existing" what it lacks
    is added, and its values are kept. If "existing_part" of the lookup has
    "other_manufacturer", it is a different part with the same MPN. Only with
    "separate_part", after a user has agreed, the new one is created next to it.
    """

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = ImportRequest

    def post(self, request):
        from .services.part_creator import create_part_from_data
        from .services.part_search import find_part

        options = _read(ImportRequest, request.data)
        mpn, manufacturer = options["mpn"], options["manufacturer"]
        category = options["category"]
        if not part_preview.is_signed(
            options["code"], request.user, mpn, manufacturer, category.pk
        ):
            raise _refusal(
                "Look the part up first. The code does not belong to this MPN, "
                "manufacturer and category, or it is older than an hour."
            )

        merged = find_part(_plugin(), mpn, manufacturer).part
        if not merged:
            raise _refusal("The distributors do not find the part anymore")
        result = create_part_from_data(
            merged,
            category.pk,
            update_existing=options["update_existing"],
            user=request.user,
            separate_part=options["separate_part"],
        )
        if not result.success and result.action != "skipped":
            _log(request, f"Part creation failed for {mpn}", result.message, "ERROR")
            raise _refusal(result.message)

        _log(request, f"Part {result.action}: {result.part_name}", result.message)
        return Response(
            {
                "action": result.action,
                "part": result.part_id,
                "name": result.part_name,
                "message": result.message,
                "errors": result.errors if result.success else [],
            }
        )


class PartCheck(APIView):
    """GET: what is missing or wrong on a part."""

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request, pk):
        return Response(part_check.check(_plugin(), _visible_part(request, pk)))


class ReceiveStock(APIView):
    """
    POST {"quantity": 10, "location": 3, "batch": "A1"}: add a new stock item.

    Without "location" it goes to the default location of the part or its category.
    """

    role_required = "stock"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = StockRequest

    def post(self, request, pk):
        from .views import _receive_stock

        part = _visible_part(request, pk)
        options = _read(StockRequest, request.data)
        answer = _receive_stock(
            request,
            part.pk,
            float(options["quantity"]),
            {"location_id": options["location"], "batch": options["batch"]},
        )
        if not answer["success"]:
            raise _refusal(answer["message"])
        return Response({"stock": answer["stock_id"], "message": answer["message"]})


def _refusal(message: str) -> ValidationError:
    # As "detail" it is shown to a language model without anything around it
    return ValidationError({"detail": message})


def _read(serializer_class, data) -> dict:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _plugin():
    from plugin import registry

    return registry.get_plugin("smartparts")


class ValueCheckRequest(serializers.Serializer):
    after = serializers.IntegerField(default=0, min_value=0)


class ValueCheckStart(APIView):
    """
    POST {"after": 0}: compare saved numbers with the distributors, in the background.

    Changes no part, but uses up the limits of the distributors. Therefore it needs the
    role to change parts, and returns the running check if there is one. "after" is the
    "stopped_after" of a check that has to go on.
    """

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = ValueCheckRequest
    rolemap = {"POST": "change"}

    def post(self, request):
        options = ValueCheckRequest(data=request.data)
        options.is_valid(raise_exception=True)
        try:
            job, is_new = value_check.start(
                request.user, options.validated_data["after"]
            )
        except value_check.AlreadyRunning:
            raise ValidationError(
                "A check of another user is already running. Try again later."
            ) from None
        if is_new:
            _log(request, "Value check started", f"{job.total} parts")
        return Response({"job": job.pk, "parts": job.total})


class ValueCheckResult(APIView):
    """GET: the progress and what was found. "?csv=true" for a file."""

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request, pk):
        job = value_check.find(pk, request.user)
        if not job:
            raise NotFound()
        state = job.errors
        if request.query_params.get("csv", "").lower() == "true":
            return self._file(state)
        return Response(
            {
                "complete": job.complete,
                "checked": job.progress,
                "parts": job.total,
                "stopped_after": state["stopped_after"],
                "wrong": state["wrong"],
                "unchecked": state["unchecked"],
            }
        )

    @staticmethod
    def _file(state) -> HttpResponse:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="value_check.csv"'
        response.write("\ufeff")  # Without it, Excel does not show µ and Ω
        columns = ["part", "name", "parameter", "saved", "distributor", "reason"]
        writer = csv.DictWriter(response, columns, restval="")
        writer.writeheader()
        writer.writerows(
            {key: value_check.for_spreadsheet(value) for key, value in row.items()}
            for row in state["wrong"] + state["unchecked"]
        )
        return response
