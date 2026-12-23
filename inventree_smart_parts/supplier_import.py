"""
The distributors in InvenTree's own dialog "Import Supplier Part".

InvenTree calls the methods in this order: get_suppliers, get_search_results, and
after the user has picked a hit get_import_data, import_part (only for a new part),
import_manufacturer_part, import_supplier_part, get_pricing_data, get_parameters.
"""

from dataclasses import replace

from django.db import transaction

from plugin.mixins import SupplierMixin, supplier

from .api_clients.base import PartData
from .services import direct_suppliers, order_check, part_creator
from .services.activity_logger import log_activity
from .services.creator import add_creation_note
from .services.data_merger import merge_part_data
from .services.parameter_normalizer import normalize_parameter, parameter_text
from .services.part_search import SOURCES, is_ready, search_all

# As the clients name the suppliers
NAMES = {
    "mouser": "Mouser",
    "digikey": "DigiKey",
    "lcsc": "LCSC",
    "element14": "Farnell / element14",
    "tme": "TME",
}


class SupplierImportMixin(SupplierMixin):
    """Offers every distributor that is enabled and has its keys."""

    def __init__(self):
        super().__init__()
        # InvenTree's setting for plugins with one supplier. It would be required.
        self.SETTINGS.pop("SUPPLIER", None)

    def get_suppliers(self) -> list:
        return [
            supplier.Supplier(slug=source, name=NAMES[source])
            for source in SOURCES
            if is_ready(self, source)
        ]

    def get_search_results(self, supplier_slug: str, term: str) -> list:
        term = term.strip()
        hits = [
            hit
            for hit in search_all(self, supplier_slug, term)
            if hit.supplier_sku and hit.mpn
        ]
        imported = _imported_parts(hits)
        results = [
            supplier.SearchResult(
                sku=hit.supplier_sku,
                id=f"{hit.supplier_sku}|{hit.mpn}",
                name=hit.name or hit.mpn,
                exact=term.lower() in (hit.mpn.lower(), hit.supplier_sku.lower()),
                description=hit.description,
                price=_price(hit),
                link=hit.supplier_url,
                image_url=hit.image_url,
                # InvenTree offers no import for these. A part that only lacks this
                # supplier part must not be named here.
                existing_part=imported.get(hit.supplier_sku.lower()),
            )
            for hit in hits
        ]
        return sorted(results, key=lambda result: not result.exact)

    def get_import_data(self, supplier_slug: str, part_id: str) -> PartData:
        sku, _, mpn = part_id.partition("|")
        # Not every distributor finds its own order numbers
        for term in filter(None, (sku, mpn)):
            for hit in search_all(self, supplier_slug, term):
                if hit.supplier_sku == sku:
                    hit.parameters = merge_part_data([hit]).parameters
                    return hit
        raise supplier.PartNotFoundError()

    def import_part(self, data: PartData, *, category, creation_user):
        from part.models import Part

        result = part_creator.create_part_from_data(
            # The user picks the parameters in the next step of the dialog
            replace(data, parameters=[]),
            category_id=category.pk if category else None,
            auto_create_companies=self.get_setting("AUTO_CREATE_MANUFACTURERS")
            and self.get_setting("AUTO_CREATE_SUPPLIERS"),
            user=creation_user,
        )
        if result.action == "skipped":
            raise supplier.PartImportError(
                f"{result.message} Open that part and import on its supplier tab."
            )
        if not result.success:
            raise supplier.PartImportError(result.message)
        _log(f"Part created: {result.part_name}", result.message, creation_user)
        return Part.objects.get(pk=result.part_id)

    def import_manufacturer_part(self, data: PartData, *, part):
        # The same company may have another spelling here
        for item in part.manufacturer_parts.filter(MPN__iexact=data.mpn):
            if order_check.same_manufacturer(item.manufacturer.name, data.manufacturer):
                return item

        manufacturer_part, _ = part_creator._create_manufacturer_part(
            part, data, self.get_setting("AUTO_CREATE_MANUFACTURERS")
        )
        if not manufacturer_part:
            raise supplier.PartImportError(
                f"There is no manufacturer '{data.manufacturer}' in InvenTree."
            )
        user = _current_user()
        direct = direct_suppliers.complete(manufacturer_part, user)
        if direct:
            _log_supplier_part(direct, user)
        return manufacturer_part

    def import_supplier_part(self, data: PartData, *, part, manufacturer_part):
        supplier_part, is_new = part_creator._create_supplier_part(
            part,
            data,
            {
                "name": data.supplier_name,
                "sku": data.supplier_sku,
                "url": data.supplier_url,
                "price_breaks": data.price_breaks,
            },
            self.get_setting("AUTO_CREATE_SUPPLIERS"),
        )
        if not supplier_part:
            raise supplier.PartImportError(
                f"There is no supplier '{data.supplier_name}' in InvenTree."
            )
        if is_new:
            user = _current_user()
            add_creation_note(supplier_part, user)
            _log_supplier_part(supplier_part, user)
        return supplier_part

    def get_pricing_data(self, data: PartData) -> dict:
        return {pb.quantity: (pb.price, pb.currency) for pb in data.price_breaks}

    def get_parameters(self, data: PartData) -> list:
        parameters = []
        for parameter in data.parameters:
            if part_creator.is_useless_value(parameter.value):
                continue
            normalized = normalize_parameter(
                parameter.name, parameter.value, parameter.unit
            )
            template = _template(parameter.name)
            parameters.append(
                supplier.ImportParameter(
                    name=parameter.name,
                    value=parameter_text(
                        normalized.value,
                        normalized.unit,
                        template.units if template else "",
                    ),
                    parameter_template=template,
                )
            )
        return parameters


def _imported_parts(hits: list) -> dict:
    """The parts that have a supplier part for one of the hits: {SKU: part}."""
    from company.models import SupplierPart

    if not hits:
        return {}
    supplier_parts = SupplierPart.objects.filter(
        supplier__name__iexact=hits[0].supplier_name,
        SKU__in=[hit.supplier_sku for hit in hits],
    ).select_related("part")
    return {item.SKU.lower(): item.part for item in supplier_parts}


def _price(hit: PartData):
    if not hit.price_breaks:
        return None
    first = min(hit.price_breaks, key=lambda price_break: price_break.quantity)
    price = f"{first.price:.5f}".rstrip("0").rstrip(".")
    return f"{first.quantity}+: {price} {first.currency}"


def _template(name: str):
    from common.models import ParameterTemplate

    templates = ParameterTemplate.objects.filter(name__iexact=name).order_by("pk")
    return next((t for t in templates if t.name == name), None) or templates.first()


def _current_user():
    """The user of the request, which InvenTree does not pass to these methods."""
    try:
        from InvenTree.context import get_current_user  # from InvenTree 1.8
    except ImportError:
        try:
            from audit.context import get_request_actor as get_current_user
        except ImportError:
            return None  # before InvenTree 1.7
    return get_current_user()


def _log_supplier_part(supplier_part, user) -> None:
    _log(
        f"Supplier parts added: {supplier_part.part.name}",
        f"{supplier_part.supplier.name} {supplier_part.SKU}",
        user,
    )


def _log(message: str, details: str, user) -> None:
    # InvenTree undoes everything if a later step of the import fails
    transaction.on_commit(
        lambda: log_activity("INFO", message, details, user, "Import dialog")
    )
