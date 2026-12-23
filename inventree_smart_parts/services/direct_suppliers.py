"""
Manufacturers that sell their parts themselves, for example a sponsor.

InvenTree only orders supplier parts. For a direct supplier, SmartParts creates
them from the manufacturer parts, with the MPN as SKU.

The switch is kept in the metadata of the company, and each supplier part that
was created here is marked in its own metadata. Turning the switch off only
touches marked parts.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from django.db import transaction

from .activity_logger import log_activity
from .creator import add_creation_note

KEY = "smartparts"
MARK = "direct_supplier"

# Values of the mark on a supplier part
CREATED = "created"
PAUSED = "paused"  # deactivated because the switch was turned off

# Supplier parts to create per call, so that a request does not time out
STEP = 200

# Rows of each list in an answer
MAX_ROWS = 50


@dataclass
class Plan:
    """What is needed so that every part of the company can be ordered."""

    missing: list = field(default_factory=list)  # ManufacturerPart
    paused: list = field(default_factory=list)  # SupplierPart
    skipped: list = field(default_factory=list)  # (ManufacturerPart, reason)


def is_enabled(company) -> bool:
    return bool(_read_mark(company))


def list_companies() -> list:
    """All manufacturers, those that are direct suppliers first."""
    from company.models import Company
    from django.db.models import Count

    companies = Company.objects.filter(is_manufacturer=True).annotate(
        part_count=Count("manufactured_parts")
    )
    rows = [
        {
            "id": company.pk,
            "name": company.name,
            "enabled": is_enabled(company),
            "manufacturer_parts": company.part_count,
        }
        for company in companies
    ]
    return sorted(rows, key=lambda row: (not row["enabled"], row["name"].lower()))


def describe(company) -> dict:
    """The state of the switch and what turning it on would do. Changes nothing."""
    from common.settings import get_global_setting

    plan = _plan(company)
    return {
        "id": company.pk,
        "name": company.name,
        "enabled": is_enabled(company),
        "events_enabled": bool(get_global_setting("ENABLE_PLUGINS_EVENTS")),
        "missing": len(plan.missing),
        "missing_parts": [_row(item) for item in plan.missing[:MAX_ROWS]],
        "paused": len(plan.paused),
        "skipped": len(plan.skipped),
        "skipped_parts": [
            {**_row(item), "reason": reason} for item, reason in plan.skipped[:MAX_ROWS]
        ],
        "similar_companies": _similar_companies(company),
    }


def turn_on(company_id: int, user=None) -> dict:
    """
    Turn the switch on and create supplier parts that are missing.

    Creates at most STEP parts. Call it again while "missing" is not 0.
    """
    with transaction.atomic():
        company = _lock(company_id)
        if not is_enabled(company) or not company.is_supplier:
            company.is_supplier = True
            _write_mark(company, True)
            company.save()

        plan = _plan(company)
        for supplier_part in plan.paused:
            supplier_part.active = True
            _write_mark(supplier_part, CREATED)
            supplier_part.save()

        for manufacturer_part in plan.missing[:STEP]:
            _create(manufacturer_part, user)

    return {
        **describe(company),
        "created": len(plan.missing[:STEP]),
        "reactivated": len(plan.paused),
    }


def turn_off(company_id: int) -> dict:
    """Turn the switch off and deactivate the parts created here, unless on order."""
    from company.models import SupplierPart
    from order.models import PurchaseOrderLineItem
    from order.status_codes import PurchaseOrderStatusGroups

    with transaction.atomic():
        company = _lock(company_id)
        _write_mark(company, False)
        company.save()

        ordered = set(
            PurchaseOrderLineItem.objects.filter(
                part__supplier=company,
                order__status__in=PurchaseOrderStatusGroups.OPEN,
            ).values_list("part_id", flat=True)
        )
        created = [
            supplier_part
            for supplier_part in SupplierPart.objects.filter(
                supplier=company, active=True
            )
            if _read_mark(supplier_part)
        ]
        unused = [item for item in created if item.pk not in ordered]
        for supplier_part in unused:
            supplier_part.active = False
            _write_mark(supplier_part, PAUSED)
            supplier_part.save()

    return {
        **describe(company),
        "deactivated": len(unused),
        "in_open_orders": len(created) - len(unused),
    }


def complete(manufacturer_part, user=None):
    """
    Create the supplier part of one manufacturer part, if it needs one.

    Returns the new SupplierPart or None.
    """
    if not is_enabled(manufacturer_part.manufacturer):
        return None

    with transaction.atomic():
        company = _lock(manufacturer_part.manufacturer_id)
        if not is_enabled(company):
            return None
        if manufacturer_part not in _plan(company, manufacturer_part.part_id).missing:
            return None
        return _create(manufacturer_part, user)


def complete_new(manufacturer_part_id: int) -> None:
    """
    Handle a manufacturer part that was added anywhere in InvenTree.

    Runs in the background worker, which has no current user. The supplier part
    is recorded for the user who added the manufacturer part.
    """
    from company.models import ManufacturerPart

    manufacturer_part = ManufacturerPart.objects.filter(pk=manufacturer_part_id).first()
    if not manufacturer_part or not is_enabled(manufacturer_part.manufacturer):
        return

    try:
        # InvenTree has an audit log since 1.7
        from audit.models import AuditLogEntry
        from auditlog.context import set_actor
    except ImportError:
        _complete_and_log(manufacturer_part, None)
        return

    entry = (
        AuditLogEntry.objects.get_for_object(manufacturer_part)
        .filter(action=AuditLogEntry.Action.CREATE)
        .first()
    )
    user = entry.actor if entry else None
    with set_actor(user):
        _complete_and_log(manufacturer_part, user)


def _complete_and_log(manufacturer_part, user) -> None:
    supplier_part = complete(manufacturer_part, user)
    if supplier_part:
        log_activity(
            "INFO",
            f"Supplier part created: {supplier_part.supplier.name} {supplier_part.SKU}",
            user=user,
            source="Event",
        )


def _plan(company, part_id=None) -> Plan:
    """Compare the manufacturer parts of a company with its supplier parts."""
    from company.models import ManufacturerPart, SupplierPart

    filters = {"part_id": part_id} if part_id else {}
    supplier_parts = SupplierPart.objects.filter(supplier=company, **filters)

    plan = Plan()
    linked = set()  # manufacturer part ids
    unlinked = set()  # part ids
    skus = set()  # (part id, SKU)
    for item in supplier_parts:
        skus.add((item.part_id, item.SKU.lower()))
        if item.manufacturer_part_id:
            linked.add(item.manufacturer_part_id)
        else:
            unlinked.add(item.part_id)
        if not item.active and _read_mark(item) == PAUSED:
            plan.paused.append(item)

    manufacturer_parts = (
        ManufacturerPart.objects.filter(manufacturer=company, **filters)
        .select_related("part")
        .order_by("pk")
    )
    for item in manufacturer_parts:
        mpn = (item.MPN or "").strip()
        key = (item.part_id, mpn.lower())
        if item.pk in linked or item.part_id in unlinked or key in skus:
            continue
        if not mpn:
            plan.skipped.append((item, "no_mpn"))
        elif not item.part.active:
            plan.skipped.append((item, "part_inactive"))
        elif not item.part.purchaseable:
            plan.skipped.append((item, "part_not_purchaseable"))
        else:
            plan.missing.append(item)
            skus.add(key)
    return plan


def _create(manufacturer_part, user):
    from company.models import SupplierPart

    supplier_part = SupplierPart(
        part=manufacturer_part.part,
        supplier_id=manufacturer_part.manufacturer_id,
        manufacturer_part=manufacturer_part,
        SKU=manufacturer_part.MPN.strip(),
        link=manufacturer_part.link,
    )
    _write_mark(supplier_part, CREATED)
    supplier_part.save()
    add_creation_note(supplier_part, user)
    return supplier_part


def _lock(company_id: int):
    """Load the company so that a second request has to wait for this one."""
    from company.models import Company

    return Company.objects.select_for_update().get(pk=company_id)


def _read_mark(item):
    return ((item.metadata or {}).get(KEY) or {}).get(MARK)


def _write_mark(item, value) -> None:
    metadata = dict(item.metadata or {})
    metadata[KEY] = {**(metadata.get(KEY) or {}), MARK: value}
    item.metadata = metadata


def _row(manufacturer_part) -> dict:
    return {
        "manufacturer_part": manufacturer_part.pk,
        "mpn": manufacturer_part.MPN or "",
        "part": manufacturer_part.part_id,
        "part_name": manufacturer_part.part.name,
    }


def _similar_companies(company) -> list:
    """Manufacturers that may be the same company under another spelling."""
    from company.models import Company

    others = Company.objects.filter(is_manufacturer=True).exclude(pk=company.pk)
    return [
        {"id": other.pk, "name": other.name}
        for other in others
        if is_similar(company.name, other.name)
    ]


def is_similar(name: str, other_name: str) -> bool:
    """True if one company name starts with all words of the other."""
    words, other_words = name_words(name), name_words(other_name)
    shared = min(len(words), len(other_words))
    return shared > 0 and words[:shared] == other_words[:shared]


def name_words(name: str) -> list:
    """ "Würth Elektronik" and "WUERTH ELECTRONICS" give the same words."""
    text = unicodedata.normalize("NFKD", name.lower().replace("ß", "ss"))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub("([aou])e", r"\1", text)
    text = re.sub(r"\bele[ck]troni[ck]s?\b", "electronic", text)
    return re.findall("[a-z0-9]+", text)
