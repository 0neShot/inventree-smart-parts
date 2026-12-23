"""
REST API of SmartParts, built with the views and permissions of InvenTree's own API.

This makes API tokens, OAuth2 scopes and roles work as in the rest of InvenTree,
and lets MCP tools call these views through inventree-mcp.
"""

from django.core.cache import cache
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from company.models import Company
from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission
from part.models import Part
from users.permissions import check_user_role

from .services import direct_suppliers, order_check
from .services.activity_logger import log_activity, source_of

PURCHASING = "purchase_order"

# How long offers can be added without asking the distributors again
OFFER_SECONDS = 15 * 60


class StrictBoolean(serializers.BooleanField):
    """Only true and false. The normal field also accepts words such as "off"."""

    def to_internal_value(self, data):
        if not isinstance(data, bool):
            self.fail("invalid", input=data)
        return data


class DirectSupplierSwitch(serializers.Serializer):
    enabled = StrictBoolean()


class DirectSupplierList(APIView):
    """GET: manufacturers, and which of them are direct suppliers."""

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request):
        return Response({"companies": direct_suppliers.list_companies()})


class DirectSupplierDetail(APIView):
    """
    GET: the state of one manufacturer and which supplier parts are missing.

    POST {"enabled": true}: turn it on and create missing supplier parts. Send it
    again while "missing" is not 0.
    POST {"enabled": false}: turn it off and deactivate the parts created this way.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = DirectSupplierSwitch

    def get(self, request, pk):
        return Response(direct_suppliers.describe(self._company(pk)))

    def post(self, request, pk):
        # RolePermission has checked "add"
        if not check_user_role(request.user, PURCHASING, "change"):
            raise PermissionDenied()

        switch = DirectSupplierSwitch(data=request.data)
        switch.is_valid(raise_exception=True)
        company = self._company(pk)
        if switch.validated_data["enabled"]:
            answer = direct_suppliers.turn_on(company.pk, request.user)
            details = f"{answer['created']} created"
            if answer["reactivated"]:
                details += f", {answer['reactivated']} activated again"
            _log(request, f"Direct supplier turned on: {company.name}", details)
        else:
            answer = direct_suppliers.turn_off(company.pk)
            _log(
                request,
                f"Direct supplier turned off: {company.name}",
                f"{answer['deactivated']} deactivated",
            )
        return Response(answer)

    @staticmethod
    def _company(pk):
        return get_object_or_404(Company, pk=pk, is_manufacturer=True)


class BomCheck(APIView):
    """
    GET: the parts of an assembly that cannot be ordered yet, and why.

    POST: create the supplier parts of direct suppliers. The other parts need a
    search, see FindSuppliers.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request, pk):
        return Response(order_check.check(_visible_part(request, pk, assembly=True)))

    def post(self, request, pk):
        assembly = _visible_part(request, pk, assembly=True)
        answer = order_check.complete_direct(assembly, request.user)
        if answer["created"]:
            _log(
                request,
                f"Supplier parts of direct suppliers added: {assembly.name}",
                f"{answer['created']} created",
            )
        return Response(answer)


class FindSuppliersRequest(serializers.Serializer):
    add = StrictBoolean(default=False)
    skus = serializers.ListField(child=serializers.CharField(), required=False)


class FindSuppliers(APIView):
    """
    GET, or POST {}: search the distributors for a part and return their offers.

    POST {"add": true}: also create supplier parts from the offers of the same
    manufacturer. With "skus" create those of the offers instead.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = FindSuppliersRequest

    def get(self, request, pk):
        part = self._part(request, pk)
        return Response({"part": part.pk, **self._search(part, False), "created": 0})

    def post(self, request, pk):
        part = self._part(request, pk)
        options = FindSuppliersRequest(data=request.data)
        options.is_valid(raise_exception=True)
        options = options.validated_data
        found = self._search(part, options["add"])
        created = []
        if options["add"]:
            created = order_check.add_offers(
                part,
                self._choose(found["offers"], options.get("skus")),
                request.user,
            )
        if created:
            _log(
                request,
                f"Supplier parts added: {part.name}",
                ", ".join(f"{item.supplier.name} {item.SKU}" for item in created),
            )
        return Response({"part": part.pk, **found, "created": len(created)})

    @staticmethod
    def _part(request, pk):
        part = _visible_part(request, pk)
        if not order_check.mpns(part):
            raise ValidationError("The part has no manufacturer part with an MPN")
        return part

    @staticmethod
    def _choose(offers: list, skus) -> list:
        if skus is None:
            return [offer for offer in offers if offer["same_manufacturer"]]
        unknown = set(skus) - {offer["sku"] for offer in offers}
        if unknown:
            raise ValidationError(f"Not offered: {', '.join(sorted(unknown))}")
        return [offer for offer in offers if offer["sku"] in skus]

    def _search(self, part, use_cache: bool) -> dict:
        from .services.part_search import found_parts, get_priority, search_sources

        mpns = order_check.mpns(part)
        key = f"smartparts-offers-{part.pk}"
        cached = cache.get(key) if use_cache else None
        # The part may have got another MPN since then
        if cached and cached["mpns"] == mpns:
            return cached["found"]

        plugin = self._plugin()
        offers, errors = [], {}
        for mpn in mpns:
            sources = search_sources(plugin, mpn)
            offers += order_check.find_offers(
                part, mpn, found_parts(sources), get_priority(plugin)
            )
            for source, answer in sources.items():
                if isinstance(answer, str):
                    errors[source] = answer

        found = {"offers": offers, "errors": errors}
        cache.set(key, {"mpns": mpns, "found": found}, OFFER_SECONDS)
        return found

    @staticmethod
    def _plugin():
        from plugin import registry

        return registry.get_plugin("smartparts")


def _log(request, message: str, details: str, level: str = "INFO") -> None:
    log_activity(level, message, details, request.user, source_of(request))


def _visible_part(request, pk, **filters):
    # RolePermission has checked the purchasing role
    if not check_user_role(request.user, "part", "view"):
        raise PermissionDenied()
    return get_object_or_404(Part, pk=pk, **filters)
