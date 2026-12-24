"""
Scan
====
Says what a scanned code stands for and what can be done with it, and books it.

The scan menu in the browser and InvenTree's own receiving by scan both use this.
Quantities are in units of the part. An order line counts in packs of its supplier.
"""

from contextlib import contextmanager
from decimal import Decimal
from typing import Optional

from django.db import transaction

from .barcode_decoder import fix_layout, parse_barcode
from .creator import created_by
from .duplicate_checker import check_duplicate
from .label_formats.base import BarcodeData
from .label_formats.plain import INVENTREE
from .stock_manager import create_stock_item, resolve_location

# So many stock items can be chosen in the menu, the newest first
STOCK_CHOICES = 6

# InvenTree links one code to a stock item. The labels of more bags that were added
# to it are in the item's metadata, as {hash of the label: True}.
ADDED_LABELS = "smartparts_labels"


class ScanError(ValueError):
    """Something that the user has to change. The browser translates the code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def clean(code: str) -> str:
    """The text as InvenTree would get it from a scanner with the right layout."""
    return fix_layout(str(code)).strip()


def describe(user, code: str, part=None, another: bool = False) -> dict:
    """
    Return what the browser shows after a scan. This changes nothing.

    "type" is "open" for something that InvenTree knows by this code, "menu" for a
    label, and "unknown" for a code of InvenTree without an object.

    Args:
        part: The part that the user chose, if the label fits several
        another: Another bag has the same code as one that is booked already
    """
    code = clean(code)
    label = parse_barcode(code)
    if not part and not another:
        known = _known(user, code)
        if known:
            return {**known, "is_label": label.source != INVENTREE}
    if label.source == INVENTREE:
        return {"type": "unknown"}

    parts = [part] if part else find_parts(label)
    return {
        "type": "menu",
        "label": {
            "mpn": label.mpn,
            "quantity": label.quantity,
            "batch": label.batch,
            "sku": label.supplier_sku,
            "order": label.po_number,
        },
        # Several manufacturers can use the same MPN
        "parts": [_part(item) for item in parts],
        "can": _permissions(user),
        "another": another,
        **(_details(user, parts[0], label) if len(parts) == 1 else {}),
    }


def find_parts(label: BarcodeData) -> list:
    """Return the parts that the label can stand for, best none or one."""
    from company.models import ManufacturerPart, SupplierPart
    from part.models import Part

    mpn, sku = label.mpn.strip(), label.supplier_sku.strip()

    def of(model, **filters) -> set:
        return set(model.objects.filter(**filters).values_list("part_id", flat=True))

    by_mpn = of(ManufacturerPart, MPN__iexact=mpn) if mpn else set()
    by_sku = of(SupplierPart, SKU__iexact=sku) if sku else set()
    found = (by_mpn & by_sku) or by_mpn or by_sku
    if not found and mpn:
        found = (
            set(Part.objects.filter(IPN__iexact=mpn).values_list("pk", flat=True))
            or set(Part.objects.filter(name__iexact=mpn).values_list("pk", flat=True))
            or of(SupplierPart, SKU__iexact=mpn)
            # The same part in another packaging, which is never created twice either
            or {check_duplicate(mpn).existing_part_id} - {None}
        )
    return list(Part.objects.filter(pk__in=found).order_by("name", "pk"))


def find_lines(label: BarcodeData, parts, placed: bool = False, **filters) -> list:
    """Return the order lines that still wait for the parts, the best match first."""
    from order.models import PurchaseOrderLineItem
    from order.status_codes import PurchaseOrderStatus, PurchaseOrderStatusGroups

    status = [PurchaseOrderStatus.PLACED.value]
    lines = PurchaseOrderLineItem.objects.filter(
        part__part__in=parts,
        order__status__in=status if placed else PurchaseOrderStatusGroups.OPEN,
        **filters,
    ).select_related("order", "order__supplier", "part", "part__part")
    return sorted(
        (line for line in lines if line.remaining() > 0),
        key=lambda line: (
            not _is_order_of(label, line.order),
            not _is_sku_of(label, line.part),
            line.order.status not in status,
            line.order_id,
            line.pk,
        ),
    )


@contextmanager
def booking(code: str, another: bool = False):
    """
    Book a label in this block, so that no bag is booked twice.

    The browser can ask twice, if the answer to the first request got lost.

    Args:
        another: It is a second bag with the same label
    """
    with transaction.atomic():
        _wait_for_turn()
        item = None if another else booked_item(clean(code))
        if item:
            raise ScanError(
                "already_booked", f"The bag is stock item {item.pk} already."
            )
        yield


def _wait_for_turn() -> None:
    """
    Let only one booking run at a time.

    Requests for the same label can name different orders and stock items, so a lock
    on those is not enough.
    """
    from plugin.models import PluginConfig

    PluginConfig.objects.select_for_update().filter(key="smartparts").first()


@transaction.atomic
def receive(user, line, quantity, code="", batch="", location=None, rest_free=False):
    """
    Receive the quantity on the order line and return the new stock items.

    Args:
        location: The ID of the location, otherwise the one the order or part asks for
        rest_free: Book what is more than the open quantity as stock without an order
    """
    from order.models import PurchaseOrder
    from order.status_codes import PurchaseOrderStatus

    quantity = _positive(quantity)
    # Two scans at the same time must not both see the same open quantity
    order = PurchaseOrder.objects.select_for_update().get(pk=line.order_id)
    line.refresh_from_db()
    if order.status != PurchaseOrderStatus.PLACED.value:
        raise ScanError("not_placed", f"The order {order.reference} is not placed.")
    if line.remaining() <= 0:
        raise ScanError("line_complete", "The order line is already complete.")
    part = line.part.part
    location = _location(part, location or getattr(line.get_destination(), "pk", None))
    pack = line.part.base_quantity(1)
    rest = max(quantity - line.remaining() * pack, 0) if rest_free else 0

    items = list(
        order.receive_line_items(
            location,
            [
                {
                    "line_item": line,
                    "quantity": (quantity - rest) / pack,
                    "location": location,
                    "batch_code": batch,
                    "barcode": _linkable(code),
                    "note": created_by(user),
                }
            ],
            user,
        )
    )
    if rest:
        items.append(_new_stock(user, part, rest, batch=batch, location=location))
    return items


@transaction.atomic
def add_new(user, part, quantity, code="", batch="", location=None):
    """Book the quantity as a new stock item and return it."""
    label = parse_barcode(clean(code))
    supplier_part = (
        part.supplier_parts.filter(SKU__iexact=label.supplier_sku).first()
        if label.supplier_sku
        else None
    )
    return _new_stock(
        user,
        part,
        _positive(quantity),
        batch=batch,
        location=_location(part, location),
        barcode=_linkable(code),
        supplier_part=supplier_part,
    )


@transaction.atomic
def add_to(user, item, quantity, code=""):
    """Add the quantity to a stock item that is there and return it."""
    from stock.models import StockItem

    quantity = _positive(quantity)
    item = StockItem.objects.select_for_update().get(pk=item.pk)
    if not item.is_in_stock() or not item.add_stock(
        quantity, user, notes=created_by(user)
    ):
        raise ScanError("not_added", f"Nothing can be added to stock item {item.pk}.")
    item.refresh_from_db()
    _link(item, _linkable(code))
    return item


def receive_by_label(
    user,
    code,
    supplier=None,
    purchase_order=None,
    line_item=None,
    location=None,
    book=True,
) -> dict:
    """
    Receive a label for InvenTree's /api/barcode/po-receive/, which its app uses.

    Returns the same as SupplierBarcodeMixin.scan_receive_item, with a line that is
    not received yet if something is missing or "book" is off.
    """
    with booking(code):
        return _receive_by_label(
            user, code, supplier, purchase_order, line_item, location, book
        )


def _receive_by_label(
    user, code, supplier, purchase_order, line_item, location, book
) -> dict:
    label = parse_barcode(clean(code))
    filters = {
        name: value
        for name, value in (
            ("pk", getattr(line_item, "pk", line_item)),
            ("order", purchase_order),
            ("order__supplier", supplier),
        )
        if value
    }
    lines = find_lines(label, find_parts(label), placed=True, **filters)
    if not filters:
        # Another supplier can deliver the same part, so the label has to say more
        lines = [
            line
            for line in lines
            if _is_order_of(label, line.order) or _is_sku_of(label, line.part)
        ]
    if len(lines) > 1:
        lines = [line for line in lines if _is_order_of(label, line.order)]
    if len(lines) != 1:
        return {
            "no_match": True,
            "supplier": None,
            "PO": None,
            "supplier_part": None,
        }

    line = lines[0]
    part = line.part.part
    place = location or line.get_destination() or part.get_default_location()
    place = getattr(place, "pk", place)
    pack = line.part.base_quantity(1)
    quantity = label.quantity / pack if label.quantity else line.remaining()
    answer = {
        "no_match": False,
        "lineitem": {
            "pk": line.pk,
            "quantity": float(quantity),
            "supplier_part": line.part_id,
            "purchase_order": line.order_id,
            "location": place,
        },
    }
    if book and label.quantity and place:
        receive(user, line, label.quantity, code, label.batch, place)
        answer["success"] = "Received purchase order line item"
    else:
        answer["action_required"] = "Quantity or location is missing"
    return answer


def default_location(part) -> Optional[dict]:
    """Return where stock of the part goes, if the part or its category says it."""
    return _place(part.get_default_location())


def _known(user, code: str) -> Optional[dict]:
    """Return the object that InvenTree finds by this code."""
    from plugin import registry
    from stock.models import StockLocation
    from users.permissions import check_user_role

    plugin = registry.get_plugin("inventreebarcode")
    match = (plugin.scan(code, user=user) if plugin else None) or {}
    for model, value in match.items():
        if not isinstance(value, dict) or not value.get("pk"):
            continue
        answer = {"type": "open", "model": model, "id": value["pk"]}
        if model == "stocklocation":
            answer.update(_place(StockLocation.objects.get(pk=value["pk"])))
        return answer
    item = booked_item(code)
    if item and check_user_role(user, "stock", "view"):
        return {"type": "open", "model": "stockitem", "id": item.pk}
    return None


def _details(user, part, label: BarcodeData) -> dict:
    """What the menu has to know about a part that is in InvenTree."""
    from users.permissions import check_user_role

    answer = {
        "location": default_location(part),
        "stock": [],
        "stock_total": 0,
        "orders": [],
        "delivered": None,
    }
    if check_user_role(user, "stock", "view"):
        items = _addable(part)
        answer["stock"] = [
            {
                "id": item.pk,
                "quantity": _number(item.quantity),
                "batch": item.batch or "",
                "location": item.location.pathstring if item.location else "",
            }
            for item in items[:STOCK_CHOICES]
        ]
        answer["stock_total"] = _number(sum(item.quantity for item in items))
    if check_user_role(user, "purchase_order", "view"):
        answer["orders"] = [_line(label, line) for line in find_lines(label, [part])]
        if not answer["orders"]:
            answer["delivered"] = _last_delivery(part)
    return answer


def _addable(part) -> list:
    from stock.models import StockItem

    items = StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part=part)
    # Nothing can be added to an item with a serial number
    return [
        item
        for item in items.select_related("location").order_by("-pk")
        if not item.serialized
    ]


def _line(label: BarcodeData, line) -> dict:
    from order.status_codes import PurchaseOrderStatus

    pack = line.part.base_quantity(1)
    return {
        "line": line.pk,
        "order": line.order_id,
        "reference": line.order.reference,
        "supplier": line.order.supplier.name if line.order.supplier else "",
        "ordered": _number(line.quantity * pack),
        "open": _number(line.remaining() * pack),
        "placed": line.order.status == PurchaseOrderStatus.PLACED.value,
        "location": _place(line.get_destination()) or default_location(line.part.part),
        "on_label": _is_order_of(label, line.order),
    }


def _last_delivery(part) -> Optional[dict]:
    """The newest order that has delivered the part, in case the bag was in it."""
    from order.models import PurchaseOrderLineItem

    line = (
        PurchaseOrderLineItem.objects.filter(part__part=part, received__gt=0)
        .select_related("order")
        .order_by("-order_id")
        .first()
    )
    return line and {"order": line.order_id, "reference": line.order.reference}


def _permissions(user) -> dict:
    from users.permissions import check_user_role

    return {
        "book": check_user_role(user, "stock", "add"),
        "receive": check_user_role(user, "purchase_order", "add"),
        "create": check_user_role(user, "part", "add"),
    }


def _new_stock(user, part, quantity, **options):
    from stock.models import StockItem

    location = options.pop("location")
    result = create_stock_item(
        part.pk, quantity, location.pk if location else None, user=user, **options
    )
    if not result["success"]:
        raise ScanError("not_booked", result["message"])
    return StockItem.objects.get(pk=result["stock_id"])


def _location(part, location_id):
    try:
        return resolve_location(part, location_id)
    except ValueError as e:
        raise ScanError("location", str(e)) from None


def _linkable(code: str) -> str:
    """
    Return the code if it can be linked to one bag, otherwise an empty text.

    A code that is only an MPN is on every bag of the part. A second bag can also
    have exactly the same label, and InvenTree links a code only once.
    """
    code = clean(code)
    label = parse_barcode(code)
    if not (label.quantity or label.batch or label.po_number):
        return ""
    return "" if booked_item(code) else code


def _link(item, code: str) -> None:
    """Let the label lead to the stock item, next to the labels that already do."""
    from InvenTree.helpers import hash_barcode

    if not code:
        return
    if not item.barcode_hash:
        item.assign_barcode(barcode_data=code)
        return
    labels = item.get_metadata(ADDED_LABELS) or {}
    item.set_metadata(ADDED_LABELS, {**labels, hash_barcode(code): True})


def booked_item(code: str):
    """Return the stock item that the label is linked to."""
    from InvenTree.helpers import hash_barcode
    from stock.models import StockItem

    if not code:
        return None
    label = hash_barcode(code)
    # A part of an item that was split off has the same metadata, so take the oldest
    return StockItem.lookup_barcode(label) or (
        StockItem.objects.filter(**{f"metadata__{ADDED_LABELS}__has_key": label})
        .order_by("pk")
        .first()
    )


def _is_order_of(label: BarcodeData, order) -> bool:
    number = label.po_number.strip().lower()
    return bool(number) and number in (
        (order.reference or "").strip().lower(),
        (order.supplier_reference or "").strip().lower(),
    )


def _is_sku_of(label: BarcodeData, supplier_part) -> bool:
    sku = label.supplier_sku.strip().lower()
    return bool(sku) and sku == (supplier_part.SKU or "").strip().lower()


def _positive(quantity) -> Decimal:
    quantity = Decimal(str(quantity))
    if not quantity.is_finite() or quantity <= 0:
        raise ScanError("quantity", "The quantity must be more than 0.")
    return quantity


def _number(value):
    """A quantity for JSON, without decimals if it has none."""
    value = float(value)
    return int(value) if value.is_integer() else value


def _place(location) -> Optional[dict]:
    if not location:
        return None
    return {
        "id": location.pk,
        "path": location.pathstring,
        "structural": location.structural,
    }


def _part(part) -> dict:
    return {
        "id": part.pk,
        "name": part.full_name,
        "description": part.description or "",
    }
