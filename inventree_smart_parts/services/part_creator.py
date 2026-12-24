"""
Part Creator
============
Orchestrates the creation of InvenTree Part, ManufacturerPart,
and SupplierPart records from merged PartData.
"""

import logging
import tempfile
import os
from typing import Optional, Dict, Any, List, Tuple
from dataclasses import dataclass, field

from ..api_clients.base import PartData
from . import category_learning, category_parameters, direct_suppliers
from .creator import add_creation_note
from .duplicate_checker import DuplicateResult, check_duplicate

logger = logging.getLogger("inventree_smart_parts.services.creator")

# ── Shared sentinel values: empty/placeholder parameter values ────────────────
# Used by both _create_parameters (DB writes) and the parameter_normalizer
# (display filtering) to guarantee consistent sanitisation.
EMPTY_SENTINELS: frozenset = frozenset(
    {
        "",
        "-",
        "--",
        "---",
        "n/a",
        "na",
        "null",
        "none",
        "unknown",
        "not specified",
        "not applicable",
        "tbd",
        "tba",
        "?",
        "\u2013",
        "\u2014",
    }
)


def is_useless_value(value) -> bool:
    """Return True if a parameter value is empty or a known placeholder."""
    if value is None:
        return True
    stripped = str(value).strip()
    return not stripped or stripped.lower() in EMPTY_SENTINELS


@dataclass
class CreationResult:
    """Result of a part creation operation."""

    success: bool = False
    part_id: Optional[int] = None
    part_name: str = ""
    action: str = ""  # 'created', 'updated', 'skipped'
    message: str = ""
    # Separate 'new' from 'already existed' for accurate reporting
    manufacturer_parts_created: List[int] = field(default_factory=list)
    manufacturer_parts_existing: List[int] = field(default_factory=list)
    supplier_parts_created: List[int] = field(default_factory=list)
    supplier_parts_existing: List[int] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    # Of the part with the same MPN, if a separate part needs the user's consent
    other_manufacturer: str = ""
    # Audit list of parameters excluded by LIMIT_PARAMETERS_TO_CATEGORY
    dropped_parameters: List[Dict] = field(default_factory=list)

    # Legacy shim so existing call-sites that read .manufacturer_parts / .supplier_parts still work
    @property
    def manufacturer_parts(self) -> List[int]:
        return self.manufacturer_parts_created + self.manufacturer_parts_existing

    @property
    def supplier_parts(self) -> List[int]:
        return self.supplier_parts_created + self.supplier_parts_existing


def create_part_from_data(
    part_data: PartData,
    category_id: Optional[int] = None,
    update_existing: bool = False,
    existing_part_id: Optional[int] = None,
    overwrite_parameters: bool = False,
    user=None,
    separate_part: bool = False,
) -> CreationResult:
    """
    Create or update an InvenTree Part from merged PartData.

    Creates:
    1. Part (core component record)
    2. ManufacturerPart (links to manufacturer company)
    3. SupplierPart (for each supplier with SKU)

    Args:
        part_data: Merged/normalized part data
        category_id: InvenTree category ID (None = uncategorized)
        update_existing: Update the part if it exists already
        existing_part_id: The part to update, if it is known. Otherwise the part
            with the same MPN is updated.
        overwrite_parameters: Replace parameter values the part already has. Only
            for values a user has reviewed, as in the dashboard editor.
        user: Who imports the part, recorded on everything that is created
        separate_part: The user has agreed to a separate part, although there is one
            with the same MPN from another manufacturer

    A part that exists already is never created again. Without update_existing the
    result is then not successful, its action is "skipped" and part_id is the
    existing part. Callers need no check of their own.

    A part with the same MPN from another manufacturer is a different one. It is only
    updated if existing_part_id names it. Without separate_part the result is
    "skipped" too, and other_manufacturer is set.

    Missing companies are created if the settings allow it, see
    _get_or_create_company. The message names those that are missing.

    Returns:
        CreationResult with details of what was created
    """
    result = CreationResult()

    try:
        from part.models import Part, PartCategory
        from company.models import (
            Company,
            ManufacturerPart,
            SupplierPart,
        )
        from django.db import transaction
        from plugin.models import PluginConfig

        # ── Pre-flight: reject structural categories immediately ───────────────
        # InvenTree forbids assigning parts to structural (group-header)
        # categories.  Catching the validation error after Part.save() and
        # silently stripping the category is wrong - it creates orphaned
        # parts.  Instead we refuse immediately with a clear error.
        if category_id:
            try:
                _cat = PartCategory.objects.get(pk=category_id)
                if getattr(_cat, "structural", False):
                    result.success = False
                    result.message = (
                        f"Category '{_cat.name}' (id={category_id}) is structural "
                        f"and cannot be assigned to parts. "
                        f"Please select a non-structural (leaf) category."
                    )
                    result.errors.append(result.message)
                    logger.warning(
                        "create_part_from_data: refused structural category "
                        "id=%s ('%s') for MPN '%s'",
                        category_id,
                        _cat.name,
                        part_data.mpn,
                    )
                    return result
            except PartCategory.DoesNotExist:
                # Category gone between UI load and save; treat as uncategorized
                logger.warning(
                    "create_part_from_data: category_id=%s not found; "
                    "proceeding uncategorized",
                    category_id,
                )
                category_id = None

        # Others wait during the transaction, so everything slow comes before it
        image = _download_image(
            part_data, update_existing, existing_part_id, separate_part
        )

        with transaction.atomic():
            # ── Step 1: Get or create the Part ──
            if not (update_existing and existing_part_id):
                # One import at a time, or two of the same part would both find nothing
                PluginConfig.objects.select_for_update().filter(
                    key="smartparts"
                ).first()
                duplicate = _find_existing(part_data, separate_part)
                existing_part_id = duplicate.existing_part_id
                if duplicate.other_manufacturer or (
                    duplicate.is_duplicate and not update_existing
                ):
                    result.action = "skipped"
                    result.part_id = duplicate.existing_part_id
                    result.part_name = duplicate.existing_part_name
                    if duplicate.other_manufacturer:
                        result.other_manufacturer = duplicate.existing_manufacturer
                        result.message = (
                            f"'{result.part_name}' (ID {result.part_id}) from "
                            f"{result.other_manufacturer} has the same MPN. The one "
                            f"from {part_data.manufacturer} is only created as a "
                            f"separate part if you agree to it."
                        )
                    else:
                        result.message = (
                            f"'{result.part_name}' (ID {result.part_id}) already "
                            f"exists, so no second part was created."
                        )
                    result.errors.append(result.message)
                    return result

            if existing_part_id:
                part = _update_existing_part(existing_part_id, part_data, category_id)
                result.action = "updated"
            else:
                part = _create_new_part(part_data, category_id, user)
                result.action = "created"

            result.part_id = part.pk
            result.part_name = part.name

            # ── Step 2: ManufacturerPart ──
            mfr_part = None
            missing = []
            if part_data.manufacturer and part_data.mpn:
                mfr_part, mfr_created = _create_manufacturer_part(part, part_data)
                if not mfr_part:
                    missing.append(f"manufacturer '{part_data.manufacturer}'")
                else:
                    if mfr_created:
                        result.manufacturer_parts_created.append(mfr_part.pk)
                    else:
                        result.manufacturer_parts_existing.append(mfr_part.pk)

            # ── Step 3: SupplierParts ──
            supplier_entries = _get_supplier_entries(part_data, part=part)
            logger.debug(
                f"Supplier pipeline for '{part_data.mpn}': "
                f"{len(supplier_entries)} entries to create"
            )

            for i, entry in enumerate(supplier_entries):
                try:
                    # Each supplier gets its own savepoint so a constraint
                    # failure on one distributor doesn't roll back the rest.
                    with transaction.atomic():
                        sup_part, sup_created = _create_supplier_part(
                            part, part_data, entry
                        )
                        if not sup_part:
                            missing.append(f"supplier '{entry['name']}'")
                        else:
                            if sup_created:
                                result.supplier_parts_created.append(sup_part.pk)
                            else:
                                result.supplier_parts_existing.append(sup_part.pk)
                except Exception as e:
                    logger.error(
                        f"Failed to create SupplierPart "
                        f"{entry.get('name', '?')}:{entry.get('sku', '?')} "
                        f"for '{part_data.mpn}': {e}",
                        exc_info=True,
                    )
                    result.errors.append(
                        f"Supplier link failed ({entry.get('name', '?')}): {e}"
                    )

            # A manufacturer that sells its parts itself is also their supplier
            if mfr_part:
                sup_part = direct_suppliers.complete(mfr_part, user)
                if sup_part:
                    result.supplier_parts_created.append(sup_part.pk)

            # ── Step 4: Add Parameters ──
            if part_data.parameters:
                dropped = _create_parameters(
                    part,
                    part_data.parameters,
                    category_id=category_id,
                    overwrite=overwrite_parameters,
                    user=user,
                )
                result.dropped_parameters = dropped

            # ── Step 5: Media Import (Image & Datasheet) ──
            from .image_handler import attach_datasheet_to_part, attach_image_to_part

            if image:
                # Saves the whole part, so with what others have changed meanwhile
                part = Part.objects.select_for_update().get(pk=part.pk)
                if not part.image:
                    attach_image_to_part(part, *image)

            if part_data.datasheet_url:
                attach_datasheet_to_part(part, part_data.datasheet_url, user)

            result.success = True
            # Build an accurate human-readable summary
            parts = []
            mc = len(result.manufacturer_parts_created)
            me = len(result.manufacturer_parts_existing)
            sc = len(result.supplier_parts_created)
            se = len(result.supplier_parts_existing)
            if mc or me:
                bits = []
                if mc:
                    bits.append(f"{mc} created")
                if me:
                    bits.append(f"{me} already existed")
                parts.append(f"manufacturer part ({', '.join(bits)})")
            if sc or se:
                bits = []
                if sc:
                    bits.append(f"{sc} created")
                if se:
                    bits.append(f"{se} already existed")
                parts.append(f"supplier part ({', '.join(bits)})")
            suffix = (": " + "; ".join(parts)) if parts else " (no linked parts)"
            result.message = f"'{part.name}' {result.action} successfully{suffix}."
            if missing:
                result.message += (
                    f" There is no {' and no '.join(missing)} in InvenTree."
                )

    except Exception as e:
        logger.error(f"Part creation failed: {e}", exc_info=True)
        result.success = False
        result.message = f"Creation failed: {str(e)}"
        result.errors.append(str(e))

    return result


def _find_existing(data: PartData, separate_part: bool) -> DuplicateResult:
    """Return the part that stands in the way of a new one."""
    duplicate = check_duplicate(data.mpn, data.manufacturer)
    if separate_part and duplicate.other_manufacturer:
        return DuplicateResult()
    return duplicate


def _download_image(
    data: PartData, update_existing: bool, part_id: Optional[int], separate_part: bool
):
    """Return the image for attach_image_to_part, or None if the part needs none."""
    from part.models import Part

    from .image_handler import download_part_image

    if not (update_existing and part_id):
        duplicate = _find_existing(data, separate_part)
        part_id = duplicate.existing_part_id
        if duplicate.other_manufacturer:
            return None
    if part_id and not update_existing:
        return None
    part = Part.objects.filter(pk=part_id).first()
    if part and part.image:
        return None
    image = download_part_image(data)
    return image if image[0] else None


def _create_new_part(data: PartData, category_id: Optional[int], user=None) -> "Part":
    """Create a new InvenTree Part.

    Uses ``full_clean()`` + ``save()`` instead of ``objects.create()`` so that
    InvenTree model validation (e.g. structural-category rejection) raises a
    ``ValidationError`` that propagates to the caller's ``transaction.atomic()``
    block and triggers a full rollback.  There is no silent stripping of the
    category on validation failure.
    """
    from part.models import Part, PartCategory

    category = None
    if category_id:
        try:
            category = PartCategory.objects.get(pk=category_id)
        except PartCategory.DoesNotExist:
            logger.warning(f"Category ID {category_id} not found")

    name = data.mpn
    if not name:
        name = "Unknown"

    # Truncate name if too long
    if len(name) > 100:
        name = name[:97] + "..."

    part = Part(
        name=name,
        description=(
            data.description[:250]
            if data.description
            else f"{data.manufacturer} {data.mpn}"
        ),
        category=category,
        IPN="",  # Let InvenTree auto-generate if configured
        active=True,
        virtual=False,
        component=True,
        purchaseable=True,
        link=data.datasheet_url or "",
        creation_user=user,
    )
    category_learning.remember(part, data.category)
    # The caller can have picked some of them for this category
    category_parameters.remember(
        part, data.raw_data.get("all_parameters", data.parameters)
    )
    # full_clean() runs Django model validators (including InvenTree's check
    # that the category is not structural).  Any ValidationError raised here
    # will propagate up through transaction.atomic() and roll back everything.
    part.full_clean()
    part.save()
    add_creation_note(part, user)

    logger.info(f"Created Part: {part.name} (ID: {part.pk})")
    return part


def _update_existing_part(
    part_id: int, data: PartData, category_id: Optional[int]
) -> "Part":
    """Update an existing InvenTree Part with new data.

    This is deliberately non-destructive: existing values are NEVER
    overwritten. Only truly empty fields receive new values.
    """
    from part.models import Part, PartCategory

    part = Part.objects.get(pk=part_id)
    changed = False

    # Never touch part.name – it was set from the MPN at creation time
    # and the user may have renamed it manually.

    if data.description and not part.description:
        part.description = data.description[:250]
        changed = True

    if data.datasheet_url and not part.link:
        part.link = data.datasheet_url
        changed = True

    if category_id and not part.category_id:
        try:
            part.category = PartCategory.objects.get(pk=category_id)
            changed = True
        except PartCategory.DoesNotExist:
            pass

    if changed:
        part.save()
    logger.info(f"Updated Part: {part.name} (ID: {part.pk}, changed={changed})")
    return part


def _create_manufacturer_part(
    part, data: PartData
) -> Tuple[Optional["ManufacturerPart"], bool]:
    """Create a ManufacturerPart linking Part to Manufacturer.

    Uses get_or_create keyed on (part, manufacturer, MPN) so that:
    - Multiple suppliers sharing the same MPN reuse one ManufacturerPart
    - Concurrent requests or retries don't hit IntegrityError

    Returns (manufacturer_part, was_created).
    """
    from company.models import Company, ManufacturerPart

    # Get or create the manufacturer company
    manufacturer = _get_or_create_company(
        name=data.manufacturer,
        is_manufacturer=True,
    )
    if not manufacturer:
        logger.warning(f"Could not find/create manufacturer: {data.manufacturer}")
        return None, False

    mfr_part, created = ManufacturerPart.objects.get_or_create(
        part=part,
        manufacturer=manufacturer,
        MPN=data.mpn,
        defaults={
            "link": data.supplier_url or "",
        },
    )

    if created:
        logger.info(f"Created ManufacturerPart: {data.mpn} (ID: {mfr_part.pk})")
    else:
        logger.debug(f"ManufacturerPart already exists: {data.mpn} (ID: {mfr_part.pk})")

    return mfr_part, created


def _get_supplier_entries(data: PartData, part=None) -> List[Dict]:
    """
    Extract supplier entries from merged PartData.

    All supplier info lives in raw_data['supplier_data'] (populated by the
    merger for every source that returned a result).  We iterate that list
    exclusively so every distributor gets a SupplierPart.

    Deduplication is performed in two stages:
    1. In-memory: case-insensitive (name, sku) check within the current list
       so one distributor never produces two identical rows.
    2. Database: any (supplier, sku) pair already linked to this part is
       excluded so re-runs / updates don't create duplicates.
    """
    from company.models import SupplierPart

    entries = []
    seen_keys: set = set()  # lower-case "name:sku" keys

    def _mem_key(name: str, sku: str) -> str:
        return f"{name.strip().lower()}:{sku.strip().lower()}"

    def _already_in_db(name: str, sku: str) -> bool:
        if part is None:
            return False
        return SupplierPart.objects.filter(
            part=part,
            supplier__name__iexact=name.strip(),
            SKU__iexact=sku.strip(),
        ).exists()

    # ── Primary path: iterate raw_data['supplier_data'] (all API sources) ──
    supplier_data_list = data.raw_data.get("supplier_data", [])
    logger.debug(
        f"_get_supplier_entries: {len(supplier_data_list)} source(s) in raw_data "
        f"for MPN '{data.mpn}'"
    )

    for sd in supplier_data_list:
        name = (sd.get("supplier_name") or "").strip()
        sku = (sd.get("supplier_sku") or "").strip()
        src = sd.get("source", "?")

        if not name or not sku:
            logger.debug(f"  [{src}] Skipped – missing supplier_name or supplier_sku")
            continue

        key = _mem_key(name, sku)
        if key in seen_keys:
            logger.debug(
                f"  [{src}] Skipped – duplicate in current batch ({name}:{sku})"
            )
            continue

        if _already_in_db(name, sku):
            logger.debug(f"  [{src}] Skipped – already in DB ({name}:{sku})")
            seen_keys.add(key)
            continue

        from ..api_clients.base import PriceBreak

        pbs = [
            PriceBreak(
                quantity=pb["qty"],
                price=pb["price"],
                currency=pb.get("currency", "EUR"),
            )
            for pb in sd.get("price_breaks", [])
        ]
        entries.append(
            {
                "name": name,
                "sku": sku,
                "url": sd.get("supplier_url", ""),
                "price_breaks": pbs,
            }
        )
        seen_keys.add(key)
        logger.debug(f"  [{src}] Queued SupplierPart: {name} / {sku}")

    # ── Fallback: if raw_data was empty (e.g. single-source non-merged path),
    #    use the top-level supplier fields from PartData directly. ──
    if not supplier_data_list and data.supplier_name and data.supplier_sku:
        name, sku = data.supplier_name.strip(), data.supplier_sku.strip()
        key = _mem_key(name, sku)
        if key not in seen_keys and not _already_in_db(name, sku):
            entries.append(
                {
                    "name": name,
                    "sku": sku,
                    "url": data.supplier_url,
                    "price_breaks": data.price_breaks,
                }
            )
            logger.debug(f"  [fallback] Queued SupplierPart: {name} / {sku}")

    logger.info(
        f"_get_supplier_entries → {len(entries)} to create for MPN '{data.mpn}': "
        f"{[e['name'] + ':' + e['sku'] for e in entries]}"
    )
    return entries


def _create_supplier_part(
    part, data: PartData, supplier_entry: Dict
) -> Tuple[Optional["SupplierPart"], bool]:
    """Create or update a SupplierPart linking Part to Supplier.

    Returns (supplier_part, was_created). was_created=False means the record
    already existed (and may have had its price breaks refreshed).
    """
    from company.models import Company, SupplierPart, SupplierPriceBreak

    supplier_name = supplier_entry["name"]
    sku = supplier_entry["sku"]
    new_price_breaks = supplier_entry.get("price_breaks", [])

    supplier = _get_or_create_company(
        name=supplier_name,
        is_supplier=True,
    )
    if not supplier:
        logger.warning(f"Could not find/create supplier: {supplier_name}")
        return None, False

    existing = SupplierPart.objects.filter(
        part__pk=part.pk,
        supplier=supplier,
        SKU=sku,
    ).first()

    if existing:
        update_fields = []

        # ── Backfill manufacturer_part if missing ──
        if not existing.manufacturer_part:
            from company.models import ManufacturerPart as MP

            mfr = MP.objects.filter(part=part, MPN__iexact=data.mpn).first()
            if mfr:
                existing.manufacturer_part = mfr
                update_fields.append("manufacturer_part")
                logger.info(
                    f"Backfilled manufacturer_part on SupplierPart {existing.pk}"
                )

        # ── Update URL if changed ──
        new_url = supplier_entry.get("url", "")
        if new_url and existing.link != new_url:
            existing.link = new_url
            update_fields.append("link")

        if update_fields:
            existing.save(update_fields=update_fields)

        # ── Refresh price breaks if new ones are provided ──
        if new_price_breaks:
            existing.pricebreaks.all().delete()
            for pb in new_price_breaks:
                try:
                    SupplierPriceBreak.objects.create(
                        part=existing,
                        quantity=pb.quantity,
                        price=pb.price,
                        price_currency=pb.currency,
                    )
                except Exception as e:
                    logger.warning(f"Failed to refresh price break for {sku}: {e}")

        logger.debug(f"SupplierPart updated (existing): {sku} @ {supplier_name}")
        return existing, False  # ← not newly created

    # ── Create new SupplierPart via get_or_create ──
    # Reuse existing ManufacturerPart (case-insensitive) — critical when
    # multiple distributors share the same MPN from the same manufacturer.
    from company.models import ManufacturerPart

    mfr_part = ManufacturerPart.objects.filter(
        part=part,
        MPN__iexact=data.mpn,
    ).first()

    try:
        sup_part, was_created = SupplierPart.objects.get_or_create(
            part=part,
            supplier=supplier,
            SKU=sku,
            defaults={
                "link": supplier_entry.get("url", ""),
                "manufacturer_part": mfr_part,
            },
        )
    except Exception as e:
        logger.error(
            f"DB error creating SupplierPart: {sku} @ {supplier_name} "
            f"(part={part.pk}, mfr_part={getattr(mfr_part, 'pk', None)}): {e}",
            exc_info=True,
        )
        raise  # Re-raise so the savepoint in the caller can catch it

    if not was_created:
        update_fields = []

        # Backfill manufacturer_part if missing (created before MfrPart existed)
        if not sup_part.manufacturer_part and mfr_part:
            sup_part.manufacturer_part = mfr_part
            update_fields.append("manufacturer_part")
            logger.info(f"Backfilled manufacturer_part on SupplierPart {sup_part.pk}")

        # Update URL if changed
        new_url = supplier_entry.get("url", "")
        if new_url and sup_part.link != new_url:
            sup_part.link = new_url
            update_fields.append("link")

        if update_fields:
            sup_part.save(update_fields=update_fields)

        logger.debug(
            f"SupplierPart already existed: {sku} @ {supplier_name} (ID: {sup_part.pk})"
        )

    for pb in new_price_breaks:
        try:
            SupplierPriceBreak.objects.get_or_create(
                part=sup_part,
                quantity=pb.quantity,
                defaults={
                    "price": pb.price,
                    "price_currency": pb.currency,
                },
            )
        except Exception as e:
            logger.warning(f"Failed to create price break for {sku}: {e}")

    if was_created:
        logger.info(
            f"Created SupplierPart: {sku} @ {supplier_name} (ID: {sup_part.pk})"
        )

    return sup_part, was_created


def _get_or_create_company(
    name: str,
    is_manufacturer: bool = False,
    is_supplier: bool = False,
) -> Optional["Company"]:
    """
    Get an existing company or create a new one.

    Returns None if it does not exist and the setting for this kind of company
    (AUTO_CREATE_MANUFACTURERS or AUTO_CREATE_SUPPLIERS) is off.
    """
    from company.models import Company
    from plugin import registry

    if not name:
        return None

    # Try exact match first
    company = Company.objects.filter(name__iexact=name.strip()).first()
    company = company or _find_other_spelling(name)
    if company:
        # Update flags if needed
        changed = False
        if is_manufacturer and not company.is_manufacturer:
            company.is_manufacturer = True
            changed = True
        if is_supplier and not company.is_supplier:
            company.is_supplier = True
            changed = True
        if changed:
            company.save()
        return company

    kind = "MANUFACTURERS" if is_manufacturer else "SUPPLIERS"
    if not registry.get_plugin("smartparts").get_setting(f"AUTO_CREATE_{kind}"):
        return None

    # Create new company
    company = Company.objects.create(
        name=name.strip(),
        is_manufacturer=is_manufacturer,
        is_supplier=is_supplier,
    )
    logger.info(
        f"Created company: {name} (manufacturer={is_manufacturer}, supplier={is_supplier})"
    )
    return company


def _find_other_spelling(name: str) -> Optional["Company"]:
    """Return "Würth Elektronik" for "WURTH ELECTRONICS" if no other company fits."""
    from company.models import Company

    from .direct_suppliers import name_words

    words = name_words(name)
    matches = [
        pk
        for pk, other in Company.objects.values_list("pk", "name")
        if words and name_words(other) == words
    ]
    return Company.objects.get(pk=matches[0]) if len(matches) == 1 else None


def _create_parameters(
    part,
    parameters: List[Any],
    category_id: Optional[int] = None,
    overwrite: bool = False,
    user=None,
) -> List[Dict]:
    """Create Parameter entries for the Part.

    Parameters with empty, whitespace-only, or known-placeholder values are
    silently dropped before any database interaction, so InvenTree never
    accumulates rows like Tolerance="-" or Voltage=N/A.

    When the plugin setting ``LIMIT_PARAMETERS_TO_CATEGORY`` is True, only
    parameters whose canonical names match a ParameterTemplate defined in the
    part's InvenTree category hierarchy are persisted. Parameters excluded
    solely by this rule are collected in the returned audit list.

    Parameters that already exist on the part are never deleted. Their values
    are kept as well, unless they are empty or ``overwrite`` is set.

    Returns:
        List of dropped-parameter audit dicts
        ``{supplier_key, value, reason}`` — empty when filtering is off or
        all parameters were accepted.
    """
    from common.models import Parameter, ParameterTemplate
    from django.contrib.contenttypes.models import ContentType

    part_type = ContentType.objects.get_for_model(part)
    skipped = 0
    dropped_audit: List[Dict] = []

    from plugin import registry

    plugin = None
    try:
        plugin = registry.get_plugin("smartparts")
    except Exception:
        pass
    from .parameter_normalizer import (
        is_parameter_ignored,
        load_learned_parameters,
        normalize_parameter,
        is_stored,
        parameter_text,
    )

    learned = load_learned_parameters()

    # ── Pre-filter: sentinel / ignored values ────────────────────────────────
    clean_params = []
    for param in parameters:
        if (
            not param.name
            or is_useless_value(getattr(param, "value", None))
            or is_parameter_ignored(param.name, learned)
        ):
            skipped += 1
            continue
        clean_params.append(param)

    # ── Category template filter ─────────────────────────────────────────────
    limit_to_category = True  # safe default
    if plugin:
        try:
            limit_to_category = bool(plugin.get_setting("LIMIT_PARAMETERS_TO_CATEGORY"))
        except Exception:
            pass

    if limit_to_category and category_id is not None:
        try:
            from part.models import PartCategory
            from ..core import get_resolved_category_templates
            from .parameter_normalizer import filter_parameters_by_category

            category = PartCategory.objects.get(pk=category_id)
            resolved_templates = get_resolved_category_templates(category)

            # Separate manual (explicitly user-added or pre-existing) from distributor params
            manual_params = [p for p in clean_params if getattr(p, "manual", False)]
            distributor_params = [
                p for p in clean_params if not getattr(p, "manual", False)
            ]

            # Normalise distributor params to dicts for the filter function
            param_dicts = [
                {
                    "name": p.name,
                    "value": getattr(p, "value", ""),
                    "unit": getattr(p, "unit", ""),
                }
                for p in distributor_params
            ]
            filter_result = filter_parameters_by_category(
                param_dicts, resolved_templates
            )
            dropped_audit = filter_result.dropped_parameters

            if filter_result.dropped_parameters:
                logger.info(
                    "LIMIT_PARAMETERS_TO_CATEGORY: dropped %d parameter(s) for "
                    "Part %s: %s",
                    len(filter_result.dropped_parameters),
                    part.pk,
                    [d["supplier_key"] for d in filter_result.dropped_parameters],
                )

            # Replace clean_params with the accepted subset + user-added manual params
            # We rebuild lightweight SimpleNamespace objects so the write loop below works unchanged.
            from types import SimpleNamespace

            accepted_distributor = [
                SimpleNamespace(
                    name=d["name"],
                    value=d["value"],
                    unit=d.get("unit", ""),
                )
                for d in filter_result.accepted_parameters
            ]
            clean_params = accepted_distributor + manual_params

        except Exception as exc:
            logger.warning(
                "LIMIT_PARAMETERS_TO_CATEGORY filter failed for Part %s "
                "(category_id=%s): %s – falling back to unfiltered import",
                part.pk,
                category_id,
                exc,
            )

    # ── Persist accepted parameters ──────────────────────────────────────────
    for param in clean_params:
        try:
            value, unit = str(param.value).strip(), getattr(param, "unit", "") or ""
            if not getattr(param, "manual", False):
                normalized = normalize_parameter(param.name, value, unit)
                value, unit = normalized.value, normalized.unit

            template, _ = ParameterTemplate.objects.get_or_create(
                name=param.name,
                defaults={"units": unit},
            )
            existing = Parameter.objects.filter(
                model_type=part_type, model_id=part.pk, template=template
            ).first()
            # InvenTree adds the parameters of the category without a value
            if existing and existing.data.strip():
                if not overwrite or is_stored(
                    existing.data, template.units, value, unit
                ):
                    continue

            parameter = existing or Parameter(
                model_type=part_type, model_id=part.pk, template=template
            )
            parameter.data = parameter_text(value, unit, template.units)[:500]
            parameter.save(updated_by=user)
            logger.debug(f"Parameter {template.name}={parameter.data} for {part.pk}")
        except Exception as e:
            logger.warning(f"Failed to create parameter {param.name}: {e}")

    if skipped:
        logger.debug(
            f"Skipped {skipped} empty/placeholder parameter(s) for Part {part.pk}"
        )

    return dropped_audit


def _attach_image(part, image_url: str):
    """Download and attach an image to a Part."""
    import requests

    try:
        response = requests.get(image_url, timeout=10, stream=True)
        response.raise_for_status()

        # Determine file extension
        content_type = response.headers.get("content-type", "")
        ext = ".jpg"
        if "png" in content_type:
            ext = ".png"
        elif "webp" in content_type:
            ext = ".webp"

        # Save to temp file then attach
        with tempfile.NamedTemporaryFile(
            suffix=ext, delete=False, prefix="smartparts_"
        ) as tmp:
            for chunk in response.iter_content(chunk_size=8192):
                tmp.write(chunk)
            tmp_path = tmp.name

        try:
            from django.core.files import File

            with open(tmp_path, "rb") as f:
                part.image.save(f"part_{part.pk}{ext}", File(f), save=True)
            logger.info(f"Attached image to Part {part.pk}")
        finally:
            os.unlink(tmp_path)

    except Exception as e:
        logger.warning(f"Failed to download/attach image: {e}")


def _attach_datasheet_link(part, datasheet_url: str):
    """Attach the datasheet link to the Part."""
    if not datasheet_url:
        return

    try:
        from common.models import Attachment
        from django.contrib.contenttypes.models import ContentType

        part_type = ContentType.objects.get_for_model(part)

        # InvenTree attachments support either file uploads or external URLs.
        Attachment.objects.get_or_create(
            model_type=part_type,
            model_id=part.pk,
            link=datasheet_url,
            defaults={"comment": "Datasheet"},
        )
        logger.info(f"Attached datasheet link to Part {part.pk}")
    except Exception as e:
        logger.warning(f"Failed to attach datasheet link: {e}")
