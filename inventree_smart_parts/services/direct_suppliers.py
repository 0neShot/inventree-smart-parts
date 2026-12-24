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

from . import company_merge
from .activity_logger import log_activity
from .creator import add_creation_note

KEY = "smartparts"
MARK = "direct_supplier"
# Set on a company that only is a supplier because of the switch
MADE_SUPPLIER = "made_supplier"

# Values of the mark on a supplier part
CREATED = "created"
PAUSED = "paused"  # deactivated because the switch was turned off

# Supplier parts to create per call, so that a request does not time out
STEP = 200

# Rows of each list in an answer
MAX_ROWS = 50

# Companies that a search returns
MAX_FOUND = 10


@dataclass
class Plan:
    """What is needed so that every part of the company can be ordered."""

    missing: list = field(default_factory=list)  # ManufacturerPart
    paused: list = field(default_factory=list)  # SupplierPart
    skipped: list = field(default_factory=list)  # (ManufacturerPart, reason)


def is_enabled(company) -> bool:
    return bool(read_mark(company))


def list_companies() -> list:
    """
    All manufacturers, those that are direct suppliers first.

    A direct supplier has two more keys: "missing" is the number of parts that still
    need a supplier part. "similar_companies" are other manufacturers that may be the
    same company, so their parts are not covered.
    """
    from company.models import Company

    companies = [
        company
        for company in _with_part_count(Company.objects.filter(is_manufacturer=True))
        if not company_merge.is_merged(company)
    ]
    rows = [_company_row(company) for company in companies]
    for company, row in zip(companies, rows):
        if row["enabled"]:
            row["missing"] = len(_plan(company).missing)
            row["similar_companies"] = [
                {"id": other["id"], "name": other["name"]}
                for other in rows
                if not other["enabled"] and is_similar(row["name"], other["name"])
            ]
    return sorted(rows, key=lambda row: (not row["enabled"], row["name"].lower()))


def search(text: str) -> list:
    """
    Find companies of any kind that can become a direct supplier.

    Those with "same_name" only differ in the spelling, such as "WURTH" and "Würth".
    """
    from company.models import Company

    wanted = " ".join(name_words(text))
    rows = []
    for company in _with_part_count(Company.objects.filter(active=True)):
        same = is_same_name(text, company.name)
        if (
            same
            or text.lower() in company.name.lower()
            or (wanted and wanted in " ".join(name_words(company.name)))
            or is_similar(text, company.name)
        ):
            rows.append({**_company_row(company), "same_name": same})
    rows.sort(
        key=lambda row: (
            not row["same_name"],
            -row["manufacturer_parts"],
            row["name"].lower(),
        )
    )
    return rows[:MAX_FOUND]


def _with_part_count(companies) -> list:
    from django.db.models import Count

    return list(companies.annotate(part_count=Count("manufactured_parts")))


def _company_row(company) -> dict:
    return {
        "id": company.pk,
        "name": company.name,
        "enabled": is_enabled(company),
        "manufacturer_parts": company.part_count,
    }


def events_enabled() -> bool:
    """Whether InvenTree tells the plugin about parts that are added by hand."""
    from common.settings import get_global_setting

    return bool(get_global_setting("ENABLE_PLUGINS_EVENTS"))


def describe(company) -> dict:
    """The state of the switch and what turning it on would do. Changes nothing."""
    plan = _plan(company)
    return {
        "id": company.pk,
        "name": company.name,
        "enabled": is_enabled(company),
        "events_enabled": events_enabled(),
        "missing": len(plan.missing),
        "missing_parts": [_row(item) for item in plan.missing[:MAX_ROWS]],
        "paused": len(plan.paused),
        "skipped": len(plan.skipped),
        "skipped_parts": [
            {**_row(item), "reason": reason} for item, reason in plan.skipped[:MAX_ROWS]
        ],
        "similar_companies": _similar_companies(company),
    }


def add_company(name: str, user=None) -> dict:
    """
    Create a company that is not in InvenTree yet, as a direct supplier.

    Raises a ValueError if there is one with this name, also in another spelling.
    """
    from company.models import Company
    from plugin.models import PluginConfig

    with transaction.atomic():
        # A second request with the same name has to wait
        PluginConfig.objects.select_for_update().filter(key=KEY).first()
        for other in Company.objects.all():
            if is_same_name(name, other.name):
                state = "" if other.active else ", but it is inactive"
                if company_merge.is_merged(other):
                    used = company_merge.current(other).name
                    state = f", but it was merged into {used}"
                raise ValueError(f"{other.name} is in InvenTree already{state}")
        company = Company.objects.create(
            name=name, is_manufacturer=True, is_supplier=False
        )
        return turn_on(company.pk, user)


def turn_on(company_id: int, user=None) -> dict:
    """
    Turn the switch on and create supplier parts that are missing.

    Creates at most STEP parts. Call it again while "missing" is not 0.
    """
    with transaction.atomic():
        company = _lock(company_id)
        is_ready = company.is_supplier and company.is_manufacturer
        if not is_enabled(company) or not is_ready:
            if not company.is_supplier:
                write_mark(company, True, MADE_SUPPLIER)
            company.is_supplier = True
            company.is_manufacturer = True
            write_mark(company, True)
            company.save()

        plan = _plan(company)
        for supplier_part in plan.paused:
            supplier_part.active = True
            write_mark(supplier_part, CREATED)
            supplier_part.save()

        for manufacturer_part in plan.missing[:STEP]:
            _create(manufacturer_part, user)

    return {
        **describe(company),
        "created": len(plan.missing[:STEP]),
        "reactivated": len(plan.paused),
    }


def turn_off(company_id: int) -> dict:
    """
    Turn the switch off and deactivate the parts created here, unless on order.

    A company that SmartParts made a supplier is none afterwards, so that it is not
    offered for new orders. It stays one if it has an order or other supplier parts.
    """
    from company.models import SupplierPart
    from order.models import PurchaseOrder, PurchaseOrderLineItem
    from order.status_codes import PurchaseOrderStatusGroups

    with transaction.atomic():
        company = _lock(company_id)
        write_mark(company, False)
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
            if read_mark(supplier_part)
        ]
        unused = [item for item in created if item.pk not in ordered]
        for supplier_part in unused:
            supplier_part.active = False
            write_mark(supplier_part, PAUSED)
            supplier_part.save()

        if (
            read_mark(company, MADE_SUPPLIER)
            and not PurchaseOrder.objects.filter(supplier=company).exists()
            and not SupplierPart.objects.filter(supplier=company, active=True).exists()
        ):
            company.is_supplier = False
            write_mark(company, False, MADE_SUPPLIER)
            company.save()

    return {
        **describe(company),
        "deactivated": len(unused),
        "in_open_orders": len(created) - len(unused),
        "is_supplier": company.is_supplier,
    }


def set_state(source, target) -> None:
    """Give the target the state of a source that is merged into it. Saves nothing."""
    suppliers = [item for item in (source, target) if item.is_supplier]
    by_smartparts = suppliers and all(
        read_mark(item, MADE_SUPPLIER) for item in suppliers
    )
    write_mark(target, bool(by_smartparts), MADE_SUPPLIER)
    write_mark(target, is_enabled(source) or is_enabled(target))
    write_mark(source, False)
    target.is_supplier = bool(suppliers)
    target.is_manufacturer = target.is_manufacturer or source.is_manufacturer


def combined_state(old, kept) -> dict:
    """The values of a supplier part that takes the place of another one."""
    active = old.active or kept.active
    if read_mark(old) and read_mark(kept):
        write_mark(kept, CREATED if active else PAUSED)
    else:
        # One of them is from the user, so the switch must not turn it off
        write_mark(kept, None)
    return {"active": active, "metadata": kept.metadata}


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
        if not item.active and read_mark(item) == PAUSED:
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
    write_mark(supplier_part, CREATED)
    supplier_part.save()
    add_creation_note(supplier_part, user)
    return supplier_part


def _lock(company_id: int):
    """Load the company so that a second request has to wait for this one."""
    from company.models import Company

    return Company.objects.select_for_update().get(pk=company_id)


def read_mark(item, mark=MARK):
    return ((item.metadata or {}).get(KEY) or {}).get(mark)


def write_mark(item, value, mark=MARK) -> None:
    metadata = dict(item.metadata or {})
    metadata[KEY] = {**(metadata.get(KEY) or {}), mark: value}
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
        if is_similar(company.name, other.name) and not company_merge.is_merged(other)
    ]


def is_similar(name: str, other_name: str) -> bool:
    """True if one company name starts with all words of the other."""
    words, other_words = name_words(name), name_words(other_name)
    shared = min(len(words), len(other_words))
    return shared > 0 and words[:shared] == other_words[:shared]


def is_same_name(name: str, other_name: str) -> bool:
    """True if the names only differ in the spelling."""
    if name.strip().lower() == other_name.strip().lower():
        return True
    words = name_words(name)
    return bool(words) and words == name_words(other_name)


def name_words(name: str) -> list:
    """ "Würth Elektronik" and "WUERTH ELECTRONICS" give the same words."""
    text = unicodedata.normalize("NFKD", name.lower().replace("ß", "ss"))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub("([aou])e", r"\1", text)
    text = re.sub(r"\bele[ck]troni[ck]s?\b", "electronic", text)
    return re.findall("[a-z0-9]+", text)
