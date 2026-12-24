"""
Merge a company into another one that is the same, such as "Wuerth" and "Würth".

InvenTree cannot do this, and deleting a company deletes its parts. Here everything
that belongs to the company moves. The company itself stays, but is inactive and
remembers where it went, so that later imports with its name use the right one.
"""

from dataclasses import dataclass

from django.contrib.contenttypes.fields import GenericRelation
from django.db import IntegrityError, models, transaction

from . import direct_suppliers

# Mark on a company: the id of the company that it was merged into
MERGED_INTO = "merged_into"

# Details that a part takes from its double if it has none itself
DETAILS = ("link", "description", "note", "packaging", "manufacturer_part_id")

# Problems to name in an answer
MAX_PROBLEMS = 10


@dataclass
class Plan:
    manufacturer_parts: list  # (part of the source, its double at the target)
    supplier_parts: list
    problems: list


def current(company):
    """The company to use instead of this one, if it was merged."""
    from company.models import Company

    seen = set()
    while company and not company.active and company.pk not in seen:
        seen.add(company.pk)
        target_id = direct_suppliers.read_mark(company, MERGED_INTO)
        target = target_id and Company.objects.filter(pk=target_id).first()
        if not target:
            break
        company = target
    return company


def current_name(name: str) -> str:
    """The name of the company to use for this name, if it was merged."""
    from company.models import Company

    company = Company.objects.filter(name__iexact=name.strip()).first()
    return current(company).name if company and not company.active else name


def is_merged(company) -> bool:
    return current(company) != company


def preview(source, target) -> dict:
    """What a merge would do. Changes nothing."""
    from order.models import PurchaseOrder, ReturnOrder, SalesOrder
    from stock.models import StockItem

    plan = _plan(source, target)
    return {
        "source": {"id": source.pk, "name": source.name},
        "target": {"id": target.pk, "name": target.name},
        "manufacturer_parts": source.manufactured_parts.count(),
        "combined_manufacturer_parts": len(plan.manufacturer_parts),
        "supplier_parts": source.supplied_parts.count(),
        "combined_supplier_parts": len(plan.supplier_parts),
        "purchase_orders": PurchaseOrder.objects.filter(supplier=source).count(),
        "other_orders": sum(
            model.objects.filter(customer=source).count()
            for model in (SalesOrder, ReturnOrder)
        ),
        "stock_items": StockItem.objects.filter(supplier_part__supplier=source).count(),
        "contacts": source.contacts.count(),
        "addresses": source.addresses.count(),
        "becomes_direct_supplier": direct_suppliers.is_enabled(source)
        and not direct_suppliers.is_enabled(target),
        "problems": plan.problems[:MAX_PROBLEMS],
    }


def merge(source_id: int, target_id: int, user=None) -> dict:
    """
    Move everything from the source to the target and set the source inactive.

    Raises a ValueError with the reason if the companies cannot be merged.
    """
    from company.models import Company, ManufacturerPart, SupplierPart
    from plugin.models import PluginConfig

    try:
        with transaction.atomic():
            # Imports and other merges have to wait
            PluginConfig.objects.select_for_update().filter(
                key=direct_suppliers.KEY
            ).first()
            companies = {
                company.pk: company
                for company in Company.objects.select_for_update()
                .filter(pk__in=(source_id, target_id))
                .order_by("pk")
            }
            source, target = companies[source_id], companies[target_id]
            done = preview(source, target)
            if done["problems"]:
                raise ValueError(". ".join(done["problems"]))

            plan = _plan(source, target)
            _keep_currency(source, target)
            for old, kept in plan.manufacturer_parts + plan.supplier_parts:
                _combine(old, kept)
            _update(
                ManufacturerPart.objects.filter(manufacturer=source),
                manufacturer=target,
            )
            _update(SupplierPart.objects.filter(supplier=source), supplier=target)
            _move_references(source, target)

            direct_suppliers.set_state(source, target)
            target.is_customer = target.is_customer or source.is_customer
            target.save()
            source.active = False
            direct_suppliers.write_mark(source, target.pk, MERGED_INTO)
            source.save()
    except IntegrityError as error:
        raise ValueError(
            f"Data of {source.name} cannot be moved, nothing was changed: {error}"
        ) from error

    if direct_suppliers.is_enabled(target):
        state = direct_suppliers.turn_on(target.pk, user)
    else:
        state = direct_suppliers.describe(target)
    return {**state, "merged": done}


def _plan(source, target) -> Plan:
    problems = []
    if source.pk == target.pk:
        problems.append("Choose two different companies")
    if not target.active:
        problems.append(f"{target.name} is inactive")
    if source.is_internal:
        problems.append(f"{source.name} is your own company")

    supplier_parts = _doubles(source.supplied_parts, target.supplied_parts, "SKU")
    for old, kept in supplier_parts:
        # Orders count in packs, so another pack size would change what was ordered
        if old.pack_quantity_native != kept.pack_quantity_native:
            problems.append(
                f"{kept.SKU} has different pack quantities, {old.pack_quantity} at "
                f"{source.name} and {kept.pack_quantity} at {target.name}. "
                "Correct one of them first"
            )
    return Plan(
        _doubles(source.manufactured_parts, target.manufactured_parts, "MPN"),
        supplier_parts,
        problems,
    )


def _doubles(source_parts, target_parts, number: str) -> list:
    """Pairs of rows for the same part with the same number."""

    def key(item):
        return item.part_id, (getattr(item, number) or "").strip().lower()

    kept = {}
    for item in target_parts.order_by("pk"):
        kept.setdefault(key(item), item)
    return [
        (item, kept[key(item)])
        for item in source_parts.order_by("pk")
        if key(item) in kept
    ]


def _keep_currency(source, target) -> None:
    """An order without a currency has the one of its company."""
    from order.models import PurchaseOrder, ReturnOrder, SalesOrder

    if source.currency_code == target.currency_code:
        return
    for model, field in (
        (PurchaseOrder, "supplier"),
        (SalesOrder, "customer"),
        (ReturnOrder, "customer"),
    ):
        orders = model.objects.filter(**{field: source}).filter(
            models.Q(order_currency="") | models.Q(order_currency=None)
        )
        _update(orders, order_currency=source.currency_code)


def _combine(old, kept) -> None:
    """Move what belongs to a part to its double, and delete the part."""
    _move_references(old, kept)

    kept.refresh_from_db()
    names = {field.attname for field in kept._meta.concrete_fields}
    values = {
        name: getattr(old, name)
        for name in DETAILS
        if name in names and getattr(old, name) and not getattr(kept, name)
    }
    if old.barcode_hash and not kept.barcode_hash:
        values["barcode_hash"] = old.barcode_hash
        values["barcode_data"] = old.barcode_data
    if "notes" in names and old.notes and old.notes != kept.notes:
        values["notes"] = "\n\n".join(filter(None, (kept.notes, old.notes)))
    if "SKU" in names:
        values.update(direct_suppliers.combined_state(old, kept))
        values["primary"] = old.primary or kept.primary

    model, pk = type(kept), kept.pk
    old.delete()
    if values:
        _update(model.objects.filter(pk=pk), **values)


def _move_references(source, target) -> None:
    """Let everything that points to the source point to the target."""
    from common.models import Attachment
    from django.contrib.contenttypes.models import ContentType

    model = type(source)
    for relation in model._meta.get_fields(include_hidden=True):
        if not relation.auto_created or relation.concrete:
            continue
        if relation.one_to_many or relation.one_to_one:
            field = relation.field.name
            _move_rows(relation.related_model, field, {field: source}, {field: target})

    content_type = ContentType.objects.get_for_model(model)
    for relation in model._meta.private_fields:
        if isinstance(relation, GenericRelation):
            kind, number = (
                relation.content_type_field_name,
                relation.object_id_field_name,
            )
            _move_rows(
                relation.related_model,
                number,
                {kind: content_type, number: source.pk},
                {kind: content_type, number: target.pk},
            )

    name = model.__name__.lower()
    _update(
        Attachment.objects.filter(model_type=name, model_id=source.pk),
        model_id=target.pk,
    )


def _move_rows(model, field: str, old: dict, new: dict) -> None:
    """Move rows, except those that the target has already, such as a price break."""
    rows = model._base_manager.filter(**old)
    if not rows.exists():
        return

    fields = {item.name for item in model._meta.concrete_fields}
    kept = model._base_manager.filter(**new)
    if "primary" in fields and kept.filter(primary=True).exists():
        _update(rows.filter(primary=True), primary=False)

    unique = [
        [name for name in names if name not in old]
        for names in (
            *model._meta.unique_together,
            *(
                constraint.fields
                for constraint in model._meta.constraints
                if isinstance(constraint, models.UniqueConstraint)
                and not constraint.condition
            ),
            *([(field,)] if model._meta.get_field(field).unique else []),
        )
        if field in names
    ]
    if unique:
        rows = rows.filter(
            pk__in=[
                row.pk
                for row in rows
                if not any(
                    kept.filter(**{name: getattr(row, name) for name in names}).exists()
                    for names in unique
                )
            ]
        )
    _update(rows, **{field: new[field]})


def _update(rows, **values) -> None:
    """Change rows and record it for the current user."""
    try:
        # InvenTree has an audit log since 1.7
        from audit.helpers import audited_update
    except ImportError:
        rows.update(**values)
    else:
        audited_update(rows, **values)
