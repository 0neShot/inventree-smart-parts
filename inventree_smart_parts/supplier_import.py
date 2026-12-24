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
from .services.category_mapper import learn_category_mapping
from .services.creator import add_creation_note
from .services.data_merger import merge_part_data
from .services.duplicate_checker import check_duplicate
from .services.parameter_normalizer import (
    filter_parameters_by_category,
    normalize_parameter,
    parameter_text,
)
from .services.part_search import (
    SOURCES,
    default_category_id,
    describe_choice,
    get_priority,
    is_ready,
    match_category,
    search_all,
    search_everywhere,
)

# As the clients name the suppliers
NAMES = {
    "mouser": "Mouser",
    "digikey": "DigiKey",
    "lcsc": "LCSC",
    "element14": "Farnell / element14",
    "tme": "TME",
}

# The entry that asks all of them
ALL = "all"


class SupplierImportMixin(SupplierMixin):
    """Offers every distributor that is enabled and has its keys."""

    def __init__(self):
        super().__init__()
        # InvenTree's setting for plugins with one supplier. It would be required.
        self.SETTINGS.pop("SUPPLIER", None)

    def get_suppliers(self) -> list:
        suppliers = [
            supplier.Supplier(slug=source, name=NAMES[source])
            for source in SOURCES
            if is_ready(self, source)
        ]
        if len(suppliers) > 1:
            suppliers.insert(0, supplier.Supplier(slug=ALL, name="All distributors"))
        return suppliers

    def get_search_results(self, supplier_slug: str, term: str) -> list:
        term = term.strip()
        parts = [
            offers
            for offers in self._search(supplier_slug, term)
            if offers[0].supplier_sku and offers[0].mpn
        ]
        imported = _imported_parts([offer for offers in parts for offer in offers])
        results = []
        for offers in parts:
            hit = offers[0]
            existing = [
                imported.get((offer.supplier_name.lower(), offer.supplier_sku.lower()))
                for offer in offers
            ]
            named = next((offer.category for offer in offers if offer.category), "")
            match = match_category(self, named)
            category = self._certain(match)
            # It decides about the parameters, so it is shown before the import
            if choice := describe_choice(match):
                text = [f"Category not certain: {choice}", hit.description]
            else:
                path = category["path"] if category else "not found"
                text = [f"Category: {path}", hit.description]
            if supplier_slug == ALL:
                number, name = hit.mpn, hit.manufacturer
                hit_id = [hit.mpn, hit.manufacturer]
                text.insert(1, ", ".join(offer.supplier_name for offer in offers))
            else:
                number, name = hit.supplier_sku, hit.name or hit.mpn
                hit_id = [hit.supplier_sku, hit.mpn]
            other = ""
            if not all(existing):
                known = check_duplicate(hit.mpn, hit.manufacturer)
                if known.other_manufacturer:
                    other = known.existing_manufacturer.replace("|", " ")
                    text.insert(
                        0,
                        f"Another part has this MPN: {known.existing_part_name} "
                        f"(ID {known.existing_part_id}) from {other}",
                    )
            hit_id.append(str(category["id"] if category else ""))
            if other:
                hit_id.append(other)
            results.append(
                supplier.SearchResult(
                    sku=number,
                    # import_dialog.js reads the category from it, and asks the user
                    # to agree to a separate part if there is another manufacturer
                    id="|".join(hit_id),
                    name=name,
                    exact=any(offer.is_exactly(term) for offer in offers),
                    description=" · ".join(filter(None, text)),
                    price=_price(hit),
                    link=hit.supplier_url,
                    image_url=next((o.image_url for o in offers if o.image_url), ""),
                    # InvenTree offers no import for these. A part that only lacks
                    # one of the supplier parts must not be named here.
                    existing_part=existing[0] if all(existing) else None,
                )
            )
        return sorted(results, key=lambda result: not result.exact)

    def get_import_data(self, supplier_slug: str, part_id: str) -> PartData:
        data = self._get_hit(supplier_slug, part_id)
        # For import_part. The ID only has it if the hit named the other part.
        data.raw_data["separate_part"] = len(part_id.split("|")) > 3
        return data

    def _get_hit(self, supplier_slug: str, part_id: str) -> PartData:
        first, second, *_ = [*part_id.split("|"), ""]
        if supplier_slug == ALL:
            mpn, manufacturer = first, second
            for offers in self._search(ALL, mpn):
                if offers[0].mpn.lower() == mpn.lower() and any(
                    offer.manufacturer.lower() == manufacturer.lower()
                    or order_check.same_manufacturer(offer.manufacturer, manufacturer)
                    for offer in offers
                ):
                    return merge_part_data(offers, get_priority(self))
            raise supplier.PartNotFoundError()

        sku, mpn = first, second
        # Not every distributor finds its own order numbers
        for term in filter(None, (sku, mpn)):
            for hit in search_all(self, supplier_slug, term):
                if hit.supplier_sku == sku:
                    return merge_part_data([hit])
        raise supplier.PartNotFoundError()

    def _search(self, supplier_slug: str, term: str) -> list:
        """Return the hits as [[offer, ...], ...], one inner list for each part."""
        if supplier_slug != ALL:
            return [[hit] for hit in search_all(self, supplier_slug, term)]
        parts = []
        for offers in search_everywhere(self, term):
            # The first offer of each distributor, and none without an order number
            by_source = {o.source: o for o in reversed(offers) if o.supplier_sku}
            if by_source:
                parts.append([o for o in offers if by_source.get(o.source) is o])
        return parts

    def _find_category(self, distributor_category: str):
        """Return the ID and path of the category that fits, except the default one."""
        return self._certain(match_category(self, distributor_category))

    def _certain(self, match):
        if match and match["id"] not in (None, default_category_id(self)):
            return match
        return None

    def import_part(self, data: PartData, *, category, creation_user):
        from part.models import Part

        category_id = category.pk if category else None
        match = self._find_category(data.category)
        corrected = False
        if category_id != default_category_id(self):
            corrected = category and (not match or match["id"] != category_id)
        elif match:
            category_id = match["id"]
        # For get_parameters. InvenTree only knows the category that was picked.
        data.raw_data["category_id"] = category_id

        result = part_creator.create_part_from_data(
            # The user picks the parameters in the next step of the dialog
            replace(
                data,
                parameters=[],
                raw_data={**data.raw_data, "all_parameters": data.parameters},
            ),
            category_id=category_id,
            user=creation_user,
            separate_part=data.raw_data.get("separate_part", False),
        )
        if result.other_manufacturer:
            raise supplier.PartImportError(
                f"{result.message} Search again to be asked for that."
            )
        if result.action == "skipped":
            raise supplier.PartImportError(
                f"{result.message} Open that part and import on its supplier tab."
            )
        if not result.success:
            raise supplier.PartImportError(result.message)
        _log(f"Part created: {result.part_name}", result.message, creation_user)
        if corrected and learn_category_mapping(data.category, category.pathstring):
            _log(
                f"Category learned: {data.category}",
                f"{category.pathstring}, because it was picked for {result.part_name}",
                creation_user,
            )
        return Part.objects.get(pk=result.part_id)

    def import_manufacturer_part(self, data: PartData, *, part):
        # The same company may have another spelling here
        for item in part.manufacturer_parts.filter(MPN__iexact=data.mpn):
            if order_check.same_manufacturer(item.manufacturer.name, data.manufacturer):
                return item

        manufacturer_part, _ = part_creator._create_manufacturer_part(part, data)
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
        user = _current_user()
        supplier_parts = []
        for entry in part_creator._get_supplier_entries(data):
            supplier_part, is_new = part_creator._create_supplier_part(
                part, data, entry
            )
            if supplier_part:
                supplier_parts.append(supplier_part)
            if is_new:
                add_creation_note(supplier_part, user)
                _log_supplier_part(supplier_part, user)
        if not supplier_parts:
            names = [item["supplier_name"] for item in data.raw_data["supplier_data"]]
            raise supplier.PartImportError(
                f"There is no supplier '{', '.join(names)}' in InvenTree."
            )
        return supplier_parts[0]

    def get_pricing_data(self, data: PartData) -> dict:
        return {pb.quantity: (pb.price, pb.currency) for pb in data.price_breaks}

    def get_parameters(self, data: PartData) -> list:
        from .core import get_resolved_category_templates

        category_id = data.raw_data.get("category_id")
        given = [
            parameter
            for parameter in data.parameters
            if not part_creator.is_useless_value(parameter.value)
        ]
        # The same assignment as in the dashboard: "Package Type" is "Package"
        wanted = get_resolved_category_templates(category_id) if category_id else {}
        fitting = {
            item["position"]: wanted[item["name"]].template
            for item in filter_parameters_by_category(
                [
                    {"name": parameter.name, "position": position}
                    for position, parameter in enumerate(given)
                ],
                wanted,
            ).accepted_parameters
        }
        parameters = []
        for position, parameter in enumerate(given):
            normalized = normalize_parameter(
                parameter.name, parameter.value, parameter.unit
            )
            template = fitting.get(position) or _template(parameter.name)
            if position not in fitting and template in fitting.values():
                template = None  # InvenTree allows each template only once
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
        return _add_category_parameters(parameters, wanted)


def _add_category_parameters(parameters: list, wanted: dict) -> list:
    """Do what InvenTree does for the category that the user picked."""
    for item in wanted.values():
        known = [p for p in parameters if p.parameter_template == item.template]
        for parameter in known:
            parameter.on_category = True
        if not known:
            parameters.append(
                supplier.ImportParameter(
                    name=item.template.name,
                    value=item.default_value,
                    on_category=True,
                    parameter_template=item.template,
                )
            )
    return sorted(parameters, key=lambda parameter: not parameter.on_category)


def _imported_parts(offers: list) -> dict:
    """The parts with a supplier part for an offer: {(supplier, SKU): part}."""
    from company.models import SupplierPart

    supplier_parts = SupplierPart.objects.filter(
        SKU__in=[offer.supplier_sku for offer in offers]
    ).select_related("part", "supplier")
    return {
        (item.supplier.name.lower(), item.SKU.lower()): item.part
        for item in supplier_parts
    }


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
