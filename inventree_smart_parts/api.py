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

from .services import bom_file, bom_import, company_merge, direct_suppliers, order_check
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


class NewDirectSupplier(serializers.Serializer):
    name = serializers.CharField(max_length=100)


class DirectSupplierList(APIView):
    """
    GET: manufacturers, and which of them are direct suppliers.
    GET ?search=...: companies of any kind that can become one.

    POST {"name": "..."}: create a company that is not in InvenTree yet as a direct
    supplier. For the others, see DirectSupplierDetail.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = NewDirectSupplier

    def get(self, request):
        text = request.query_params.get("search", "").strip()
        if text:
            return Response({"companies": direct_suppliers.search(text)})
        return Response(
            {
                "companies": direct_suppliers.list_companies(),
                "events_enabled": direct_suppliers.events_enabled(),
            }
        )

    def post(self, request):
        options = NewDirectSupplier(data=request.data)
        options.is_valid(raise_exception=True)
        try:
            answer = direct_suppliers.add_company(
                options.validated_data["name"], request.user
            )
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        _log(request, f"Direct supplier turned on: {answer['name']}", "Company created")
        return Response(answer)


class DirectSupplierDetail(APIView):
    """
    GET: the state of one company and which supplier parts are missing.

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
        return get_object_or_404(Company, pk=pk)


class MergeRequest(serializers.Serializer):
    source = serializers.IntegerField()


class CompanyMerge(APIView):
    """
    GET ?source=ID: what moves if the source is merged into this company.

    POST {"source": ID}: merge it. The source is inactive afterwards.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = MergeRequest

    def get(self, request, pk):
        source, target = self._companies(request.query_params, pk)
        return Response(company_merge.preview(source, target))

    def post(self, request, pk):
        # RolePermission has checked "add". Parts that exist twice are deleted
        for role in ("change", "delete"):
            if not check_user_role(request.user, PURCHASING, role):
                raise PermissionDenied()

        source, target = self._companies(request.data, pk)
        try:
            answer = company_merge.merge(source.pk, target.pk, request.user)
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        done = answer["merged"]
        _log(
            request,
            f"Company merged: {source.name} into {target.name}",
            f"{done['manufacturer_parts']} manufacturer parts, "
            f"{done['supplier_parts']} supplier parts, "
            f"{done['purchase_orders'] + done['other_orders']} orders moved",
        )
        return Response(answer)

    @staticmethod
    def _companies(data, pk):
        options = MergeRequest(data=data)
        options.is_valid(raise_exception=True)
        source = get_object_or_404(Company, pk=options.validated_data["source"])
        return source, get_object_or_404(Company, pk=pk)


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


def _texts():
    return serializers.DictField(child=serializers.CharField(allow_blank=True))


class BomImportRequest(serializers.Serializer):
    action = serializers.ChoiceField(
        ["check", "create", "open", "update"], default="check"
    )
    file = serializers.FileField(required=False)
    text = serializers.CharField(required=False)
    columns = serializers.JSONField(required=False)
    edits = serializers.JSONField(required=False)

    def validate_columns(self, value):
        return _texts().run_validation(value)

    def validate_edits(self, value):
        return serializers.DictField(child=_texts()).run_validation(value)

    def validate(self, data):
        if ("file" in data) == ("text" in data):
            raise serializers.ValidationError("Send either a file or text")
        return data


class BomImport(APIView):
    """
    POST a BOM file, or its CSV content as "text", for an assembly.

    "action": "check" finds the parts and changes nothing. "create" lets a batch
    create the missing ones, see batch/status/<job>/. "open" starts a session of
    InvenTree's importer, in which the user checks and imports the lines that the BOM
    does not have yet. "update" does the same for the lines that are different there,
    see "in_bom". Nothing removes the parts in "not_in_file".

    The answer says which columns were used. "columns" chooses others, for example
    {"mpn": "Value"}, with "" for none. "edits" corrects lines by the numbers in their
    "rows", for example {"3": {"mpn": "LM358", "manufacturer": "TI"}}. A line with a
    "doubt" should be checked. Send both again with every action.

    A line with an "other_manufacturer" has the MPN of a different part. If the user
    agrees to a separate one, add "separate_part": "yes" to its edits.
    """

    role_required = "bom"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = BomImportRequest

    def post(self, request, pk):
        assembly = _visible_part(request, pk, assembly=True)
        options = BomImportRequest(data=request.data)
        options.is_valid(raise_exception=True)
        options = options.validated_data
        file = options.get("file")
        name = file.name if file else "bom.csv"
        bom, matches = self.read(
            assembly,
            name,
            file.read() if file else options["text"].encode(),
            options.get("columns"),
            options.get("edits"),
        )
        # To check, the columns are enough: the user may have to choose others
        if not bom.lines and options["action"] != "check":
            raise ValidationError({"detail": "The file has no components"})

        answer = self.describe(assembly, bom, matches)
        if options["action"] == "create":
            answer["job"] = self.create_parts(request, matches, name)
        elif options["action"] != "check":
            answer["session"] = self._start(request, assembly, matches, options)
            _log(request, f"BOM import opened: {assembly.name}", name)
        return Response(answer)

    @staticmethod
    def read(assembly, name, content, columns, edits):
        try:
            bom = bom_file.read(name, content, columns, edits)
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        return bom, bom_import.match(assembly, bom.lines)

    @classmethod
    def describe(cls, assembly, bom, matches) -> dict:
        return {
            "headers": bom.headers,
            "columns": bom.columns,
            "rows": [cls._row(item) for item in matches],
            "skipped": bom.skipped,
            "not_in_file": [
                {
                    "part": item.sub_part_id,
                    "part_name": item.sub_part.full_name,
                    "amount": item.raw_amount or str(item.quantity.normalize()),
                    "reference": item.reference,
                }
                for item in bom_import.not_in_file(assembly, matches)
            ],
        }

    @staticmethod
    def _start(request, assembly, matches, options):
        start = bom_import.start_session
        if options["action"] == "update":
            if not check_user_role(request.user, "bom", "change"):
                raise PermissionDenied()
            start = bom_import.start_update
        try:
            return start(assembly, matches, request.user).pk
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None

    @staticmethod
    def create_parts(request, matches, name):
        from .batch import jobs

        if not check_user_role(request.user, "part", "add"):
            raise PermissionDenied()
        rows = {
            (item.line.mpn.lower(), item.line.manufacturer.lower()): {
                "mpn": item.line.mpn,
                "manufacturer": item.line.manufacturer,
                "separate_part": item.line.separate_part,
            }
            for item in matches
            if item.status == bom_import.MISSING
        }
        if not rows:
            raise ValidationError({"detail": "No parts are missing"})
        return jobs.start(list(rows.values()), request.user, file_name=name)

    @staticmethod
    def _row(item) -> dict:
        return {
            "mpn": item.line.mpn,
            "manufacturer": item.line.manufacturer,
            "description": item.line.description,
            "amount": item.line.amount,
            "references": item.line.references,
            "rows": item.line.rows,
            "doubt": item.line.doubt,
            "separate_part": item.line.separate_part,
            "status": item.status,
            "part": item.part.pk if item.part else None,
            "part_name": item.part.full_name if item.part else "",
            "other_manufacturer": item.other_manufacturer,
            "in_bom": item.in_bom,
            "bom_amount": item.item.raw_amount if item.item else "",
            "bom_reference": item.item.reference if item.item else "",
        }


def _log(request, message: str, details: str, level: str = "INFO") -> None:
    log_activity(level, message, details, request.user, source_of(request))


def _visible_part(request, pk, **filters):
    # RolePermission has checked the purchasing role
    if not check_user_role(request.user, "part", "view"):
        raise PermissionDenied()
    return get_object_or_404(Part, pk=pk, **filters)
