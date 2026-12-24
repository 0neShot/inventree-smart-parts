"""
Which parts of a BOM cannot be ordered yet, because they have no supplier part.

Offers are only made from order numbers that a distributor returned, and only
offers can be added, so nobody can add an order number that does not exist.
"""

from django.db import transaction

from ..api_clients.base import PartData, PriceBreak
from . import direct_suppliers
from .creator import add_creation_note
from .data_merger import split_by_part
from .links import usable

# Searches per part, if it has several manufacturer parts
MAX_MPNS = 3

# Manufacturers that were taken over. Distributors use both names for one part.
NEW_NAMES = {
    "altera": "intel",
    "atmel": "microchip",
    "cypress": "infineon",
    "dale": "vishay",
    "fairchild": "onsemi",
    "freescale": "nxp",
    "intersil": "renesas",
    "linear": "analog",
    "maxim": "analog",
    "micrel": "microchip",
    "microsemi": "microchip",
    "on": "onsemi",
    "phycomp": "yageo",
    "siliconix": "vishay",
    "spansion": "infineon",
}

# First words that say nothing about the company
PLACES = "american china general guangdong hong japan jiangsu shanghai shenzhen taiwan"


def check(assembly) -> dict:
    """List the parts of the BOM and its sub-assemblies that cannot be ordered."""
    needed = {}
    _collect(assembly, needed, {assembly.pk})
    rows = [_row(part, references) for part, references in needed.values()]
    missing = [row for row in rows if row["reason"]]
    return {
        "id": assembly.pk,
        "name": assembly.name,
        "parts": len(rows),
        "missing": len(missing),
        "missing_parts": missing,
    }


def complete_direct(assembly, user) -> dict:
    """Create the supplier parts that need no search."""
    needed = {}
    _collect(assembly, needed, {assembly.pk})
    created = 0
    with transaction.atomic():
        for part, _ in needed.values():
            if _reason(part) != "direct_supplier":
                continue
            for manufacturer_part in _manufacturer_parts(part):
                if direct_suppliers.complete(manufacturer_part, user):
                    created += 1
    return {**check(assembly), "created": created}


def mpns(part) -> list:
    """The MPNs to search the distributors for."""
    found = []
    for item in _manufacturer_parts(part):
        mpn = (item.MPN or "").strip()
        if mpn and mpn not in found:
            found.append(mpn)
    return found[:MAX_MPNS]


def find_offers(part, mpn: str, results: list, priority: list) -> list:
    """Turn the search results for one MPN into offers for this part."""
    manufacturers = [
        item.manufacturer.name
        for item in _manufacturer_parts(part)
        if (item.MPN or "").strip() == mpn
    ]
    # With the wanted part among the results, all others are sorted out
    wanted = PartData(mpn=mpn, source="inventree")
    same_part, _ = split_by_part([wanted, *results], mpn, priority)

    return [
        {
            "source": result.source,
            "supplier": result.supplier_name,
            "sku": str(result.supplier_sku).strip(),
            "mpn": mpn,
            "manufacturer": result.manufacturer,
            "same_manufacturer": any(
                same_manufacturer(result.manufacturer, name) for name in manufacturers
            ),
            "url": result.supplier_url,
            "stock": result.stock_available,
            "price_breaks": [
                {"quantity": pb.quantity, "price": pb.price, "currency": pb.currency}
                for pb in result.price_breaks
            ],
        }
        for result in same_part
        if result is not wanted
        and result.supplier_name
        and str(result.supplier_sku or "").strip()
    ]


def same_manufacturer(name: str, other_name: str) -> bool:
    """
    Compare names as distributors shorten them: "TI", "ST" or "onsemi".

    This is looser than comparing companies, because the MPN is the same already.
    """
    words, other_words = (
        direct_suppliers.name_words(name),
        direct_suppliers.name_words(other_name),
    )
    if words and other_words:
        # "Vishay / Dale" and "Vishay Semiconductor Diodes Division"
        first, other_first = (
            NEW_NAMES.get(item[0], item[0]) for item in (words, other_words)
        )
        if first == other_first and len(first) > 2 and first not in PLACES.split():
            return True
    short, long = sorted(("".join(words), "".join(other_words)), key=len)
    initials = {"".join(word[0] for word in item) for item in (words, other_words)}
    return len(short) > 1 and (long.startswith(short) or short in initials)


def add_offers(part, offers: list, user) -> list:
    """Create supplier parts from offers. Returns the new ones."""
    from .part_creator import _create_supplier_part

    created = []
    with transaction.atomic():
        for offer in offers:
            supplier_part, is_new = _create_supplier_part(
                part,
                PartData(mpn=offer["mpn"]),
                {
                    "name": offer["supplier"],
                    "sku": offer["sku"],
                    "url": usable(offer["url"]),
                    "price_breaks": [PriceBreak(**pb) for pb in offer["price_breaks"]],
                },
            )
            if supplier_part and is_new:
                add_creation_note(supplier_part, user)
                created.append(supplier_part)
    return created


def _collect(assembly, needed: dict, visited: set) -> None:
    """Add the parts to buy for this assembly to needed: {part id: (part, refs)}."""
    for item in assembly.get_bom_items().select_related("sub_part"):
        part = item.sub_part
        if part.virtual:
            continue

        # A sub-assembly is built from its own BOM, unless it can be bought
        if part.assembly and not _can_be_ordered(part) and part.has_bom:
            if part.pk not in visited:
                visited.add(part.pk)
                _collect(part, needed, visited)
            continue

        _, references = needed.setdefault(part.pk, (part, []))
        if item.reference:
            references.append(item.reference)


def _can_be_ordered(part) -> bool:
    return (
        part.active
        and part.purchaseable
        and part.supplier_parts.filter(active=True, supplier__active=True).exists()
    )


def _reason(part) -> str:
    """Why the part cannot be ordered, or an empty string if it can."""
    if _can_be_ordered(part):
        return ""
    if not part.active:
        return "part_inactive"
    if part.assembly:
        return "empty_assembly"
    if not part.purchaseable:
        return "part_not_purchaseable"
    if part.supplier_parts.exists():
        return "supplier_parts_inactive"
    if not mpns(part):
        return "no_mpn"
    if any(
        direct_suppliers.is_enabled(item.manufacturer)
        for item in _manufacturer_parts(part)
        if (item.MPN or "").strip()
    ):
        return "direct_supplier"
    return "no_supplier_part"


def _manufacturer_parts(part):
    return part.manufacturer_parts.select_related("manufacturer").order_by("pk")


def _row(part, references: list) -> dict:
    return {
        "part": part.pk,
        "name": part.name,
        "mpns": mpns(part),
        "references": references,
        "reason": _reason(part),
    }
