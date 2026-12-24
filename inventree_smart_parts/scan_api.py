"""
REST API of the scan menu in ui/scan_menu.js.

Like part_api.py, it uses the views and permissions of InvenTree's own API. Errors
have a "code", so that the browser can show them in the user's language.
"""

import secrets

from django.core.exceptions import ValidationError as ModelError
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission
from order.models import PurchaseOrderLineItem
from part.models import Part
from stock.models import StockItem
from users.permissions import check_user_role

from .api import StrictBoolean, _log
from .part_api import (
    ImportRequest,
    PartImport,
    PartLookup,
    StockRequest,
    _plugin,
    _read,
)
from .services import scan
from .services.part_search import failures

# Codes in the menu. Only characters that every keyboard layout types alike, and
# InvenTree has no such codes itself.
CODE_PREFIX = "SPM"


class ScanRequest(serializers.Serializer):
    barcode = serializers.CharField(max_length=4095, trim_whitespace=False)
    part = serializers.PrimaryKeyRelatedField(
        queryset=Part.objects.all(), default=None, allow_null=True
    )
    another = StrictBoolean(default=False)


class CreateRequest(ImportRequest):
    learn = StrictBoolean(default=False)


class BookRequest(StockRequest):
    action = serializers.ChoiceField(["receive", "new", "add"])
    barcode = serializers.CharField(
        max_length=4095, default="", allow_blank=True, trim_whitespace=False
    )
    part = serializers.PrimaryKeyRelatedField(
        queryset=Part.objects.all(), required=False
    )
    line = serializers.PrimaryKeyRelatedField(
        queryset=PurchaseOrderLineItem.objects.all(), required=False
    )
    stock = serializers.PrimaryKeyRelatedField(
        queryset=StockItem.objects.all(), required=False
    )
    rest_free = StrictBoolean(default=False)
    another = StrictBoolean(default=False)

    def validate(self, data):
        needed = {"receive": "line", "new": "part", "add": "stock"}[data["action"]]
        if not data.get(needed):
            raise ValidationError({needed: "This field is required."})
        return data


class PrintRequest(serializers.Serializer):
    stock = serializers.IntegerField()


class CodesRequest(serializers.Serializer):
    count = serializers.IntegerField(min_value=1, max_value=60, default=30)


class Scan(APIView):
    """
    POST {"barcode": "..."}: what the code stands for and what can be done with it.

    This changes nothing, see services/scan.py. "part" chooses one of "parts", and
    "another" is for a second bag with the code of one that is booked already.
    """

    permission_classes = [IsAuthenticatedOrReadScope]
    serializer_class = ScanRequest

    def post(self, request):
        options = _read(ScanRequest, request.data)
        answer = scan.describe(
            request.user, options["barcode"], options["part"], options["another"]
        )
        if answer["type"] == "menu":
            _need(request, "part", "view")
        return Response(answer)


class ScanSearch(PartLookup):
    """
    GET like part-lookup/, and where stock of the new part would go.

    "failed" has the distributors that could not be asked, and why.
    """

    def get(self, request):
        response = super().get(request)
        category = (response.data.get("category") or {}).get("id")
        response.data["location"] = (
            scan.default_location(Part(category_id=category)) if category else None
        )
        response.data["failed"] = failures(_plugin(), response.data["errors"])
        return response


class ScanCreate(PartImport):
    """
    POST like part-import/.

    With "learn" the category that the user chose is used for the next parts too.
    """

    serializer_class = CreateRequest

    def post(self, request):
        response = super().post(request)
        options = _read(CreateRequest, request.data)
        if options["learn"] and response.data["action"] == "created":
            self._learn(response.data["part"], options["category"])
        return response

    @staticmethod
    def _learn(part_id, category):
        from .services import category_learning
        from .services.category_mapper import learn_category_mapping

        noted = category_learning.imported_category(Part.objects.get(pk=part_id))
        if noted:
            learn_category_mapping(noted["name"], category.pathstring)


class ScanBook(APIView):
    """
    POST {"action", "quantity", "location", "batch", "barcode"}: book a label.

    "receive" needs the "line" of an order, "new" a "part", and "add" a "stock" item.
    With "rest_free", what is more than the open quantity becomes stock without an
    order. A label that is linked to stock already needs "another", for a second bag
    with the same label. The answer has the stock items, the one with the label first.
    """

    role_required = "stock"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = BookRequest

    def post(self, request):
        options = _read(BookRequest, request.data)
        user, action, quantity = request.user, options["action"], options["quantity"]
        place = {
            "code": options["barcode"],
            "batch": options["batch"],
            "location": options["location"],
        }
        order = None
        try:
            with scan.booking(options["barcode"], options["another"]):
                if action == "receive":
                    _need(request, "purchase_order", "add")
                    line = options["line"]
                    order = line.order.reference
                    items = scan.receive(
                        user, line, quantity, rest_free=options["rest_free"], **place
                    )
                elif action == "new":
                    items = [scan.add_new(user, options["part"], quantity, **place)]
                else:
                    items = [
                        scan.add_to(
                            user, options["stock"], quantity, options["barcode"]
                        )
                    ]
        except scan.ScanError as e:
            raise ValidationError({"detail": str(e), "code": e.code}) from None
        except ModelError as e:
            # From InvenTree or another plugin, already in the user's language
            raise ValidationError(
                {"detail": " ".join(e.messages), "code": "inventree"}
            ) from None

        for item in items:
            booked = quantity if action == "add" else item.quantity
            _log(
                request,
                f"Stock received: {booked.normalize():f} x {item.part.name}",
                f"Scan menu, {f'order {order}' if order else action}, "
                f"stock item {item.pk}",
            )
        return Response(
            {
                "stock": [item.pk for item in items],
                "part": items[0].part_id if items else None,
                "location": (
                    items[0].location.pathstring if items and items[0].location else ""
                ),
            }
        )


class ScanPrint(APIView):
    """POST {"stock": 5}: print the label of a stock item, as set in the settings."""

    role_required = "stock"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = PrintRequest

    def post(self, request):
        from .services.stock_manager import default_label_template
        from .views import _label_template_setting, _print_label

        item = get_object_or_404(
            StockItem, pk=_read(PrintRequest, request.data)["stock"]
        )
        plugin = _plugin()
        template = default_label_template(_label_template_setting(plugin))
        if not template:
            raise ValidationError(
                {"detail": "InvenTree has no label template.", "code": "no_template"}
            )
        answer = _print_label(
            request, item.pk, template, plugin.get_setting("DEFAULT_PRINT_PLUGIN") or ""
        )
        if not answer["success"]:
            raise ValidationError({"detail": answer["message"], "code": "print"})
        return Response({"url": answer.get("url")})


class ScanCodes(APIView):
    """
    GET ?count=30: QR codes for the choices of a menu, as rows of 0 and 1.

    They are random, so that a code from an earlier menu does nothing.
    """

    permission_classes = [IsAuthenticatedOrReadScope]

    def get(self, request):
        import qrcode  # part of InvenTree

        count = _read(CodesRequest, request.query_params)["count"]
        numbers = secrets.SystemRandom().sample(range(10**8), count)
        codes = []
        for number in numbers:
            text = f"{CODE_PREFIX}{number:08d}"
            qr = qrcode.QRCode(border=0)
            qr.add_data(text)
            qr.make(fit=True)
            rows = ["".join("01"[bool(dot)] for dot in row) for row in qr.modules]
            codes.append({"text": text, "rows": rows})
        return Response({"codes": codes})


def _need(request, role: str, action: str) -> None:
    if not check_user_role(request.user, role, action):
        raise PermissionDenied()
