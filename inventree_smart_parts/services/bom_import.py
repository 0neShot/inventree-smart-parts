"""
Prepares a BOM file for InvenTree's own importer.

The importer needs parts that exist, and it cannot read Altium files. SmartParts
finds the part for each line and starts an import session with them. The user checks
the rows there. A line without a clear part has no part in the session either, so
InvenTree asks for it.

A part is never added to the BOM twice. If it is there already, its line is updated
in a session of its own, because InvenTree either adds or updates in a session.
"""

import csv
import io
import re
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.db import transaction

from .bom_file import Line, number
from .duplicate_checker import check_duplicate
from .order_check import same_manufacturer

# What is known about the part of a line
FOUND = "found"
MISSING = "missing"  # can be created from the distributors
AMBIGUOUS = "ambiguous"  # several parts have this MPN
NO_MPN = "no_mpn"

# How a line compares with the BOM as it is
NEW = ""
SAME = "same"
CHANGED = "changed"
SEVERAL = "several"  # the BOM has the part more than once, and not like the file


@dataclass
class Match:
    line: Line
    status: str
    part: object = None
    # Who makes the part with this MPN, if it is not the manufacturer of the file
    other_manufacturer: str = ""
    in_bom: str = NEW
    item: object = None  # the BomItem, if it is the only one


def match(assembly, lines: list) -> list:
    """Find the part for each line and compare it with the BOM."""
    items = list(assembly.bom_items.select_related("sub_part"))
    found = [_match(line) for line in lines]
    for entry in found:
        _match_references(entry, items)
    matches = _merge(found)
    for entry in matches:
        if entry.part:
            _compare(entry, [i for i in items if i.sub_part_id == entry.part.pk])
    return matches


def not_in_file(assembly, matches: list) -> list:
    """Return the BomItems of parts that no line has. Nothing removes them."""
    parts = [entry.part.pk for entry in matches if entry.part]
    return list(
        assembly.bom_items.exclude(sub_part__in=parts).select_related("sub_part")
    )


def _match_references(entry: Match, items: list) -> None:
    """Find the part that someone picked by hand in an earlier import."""
    if entry.status not in (NO_MPN, AMBIGUOUS) or not entry.line.references:
        return
    wanted = set(entry.line.references)
    same = [item for item in items if _references(item) == wanted]
    if len(same) != 1:
        return
    part = same[0].sub_part
    if (
        entry.status == AMBIGUOUS
        and not part.manufacturer_parts.filter(MPN__iexact=entry.line.mpn).exists()
    ):
        return
    entry.status, entry.part, entry.other_manufacturer = FOUND, part, ""


def _merge(matches: list) -> list:
    """Make one line of those for the same part, such as with two spellings."""
    merged = []
    for entry in matches:
        same = next(
            (
                other
                for other in merged
                if entry.part
                and other.part == entry.part
                and number(other.line.amount) is not None
                and number(entry.line.amount) is not None
            ),
            None,
        )
        if same:
            same.line.add(entry.line)
        else:
            merged.append(entry)
    return merged


def _compare(entry: Match, items: list) -> None:
    if not items:
        return
    line = entry.line
    references = set().union(*map(_references, items))
    # A file without designators says nothing about them
    is_same = not line.references or set(line.references) == references
    if len(items) == 1:
        entry.item = items[0]
        is_same = is_same and _is_amount(items[0], line.amount)
        entry.in_bom = SAME if is_same else CHANGED
    else:
        total = sum(item.quantity for item in items)
        is_same = is_same and number(line.amount) == total
        entry.in_bom = SAME if is_same else SEVERAL


def _is_amount(item, amount: str) -> bool:
    value = number(amount)
    if value is not None:
        return value == item.quantity
    return amount.replace(" ", "") == (item.raw_amount or "").replace(" ", "")


def _references(item) -> set:
    return set(re.findall(r"[^\s,;]+", item.reference or ""))


def _match(line: Line) -> Match:
    from company.models import ManufacturerPart
    from part.models import Part

    if not line.mpn:
        return Match(line, NO_MPN)

    same = list(
        ManufacturerPart.objects.filter(MPN__iexact=line.mpn).select_related(
            "part", "manufacturer"
        )
    )
    # The same MPN can be another part at another manufacturer
    fitting = [
        item
        for item in same
        if line.manufacturer
        and item.manufacturer
        and same_manufacturer(item.manufacturer.name, line.manufacturer)
    ]
    parts = {item.part_id: item for item in fitting or same}
    if fitting or not line.separate_part:
        other = ""
        if line.manufacturer and not fitting:
            names = {item.manufacturer.name for item in same if item.manufacturer}
            other = ", ".join(sorted(names))
        if len(parts) > 1:
            return Match(line, AMBIGUOUS, other_manufacturer=other)
        if parts:
            return Match(line, FOUND, next(iter(parts.values())).part, other)

    # The same check that keeps an import from creating the part a second time
    known = check_duplicate(line.mpn, line.manufacturer)
    if not known.is_duplicate or (known.other_manufacturer and line.separate_part):
        return Match(line, MISSING)
    other = known.existing_manufacturer if known.other_manufacturer else ""
    return Match(line, FOUND, Part.objects.get(pk=known.existing_part_id), other)


def start_session(assembly, matches: list, user):
    """
    Create a session of InvenTree's importer that adds the lines missing in the BOM.
    """
    rows = []
    for entry in matches:
        line = entry.line
        if entry.in_bom:
            continue
        known = [line.mpn, line.manufacturer, line.description]
        rows.append(
            {
                "sub_part": entry.part.pk if entry.part else "",
                "raw_amount": line.amount,
                "reference": ", ".join(line.references),
                # Otherwise nobody could tell which part is wanted
                "note": "" if entry.part else ", ".join(filter(None, known))[:500],
            }
        )
    return _start(assembly, rows, user, update=False)


def start_update(assembly, matches: list, user):
    """Create a session that changes the lines of the BOM to what the file says."""
    rows = [
        {
            "id": entry.item.pk,
            "sub_part": entry.part.pk,
            "raw_amount": entry.line.amount,
            "reference": ", ".join(entry.line.references) or entry.item.reference,
        }
        for entry in matches
        if entry.in_bom == CHANGED
    ]
    return _start(assembly, rows, user, update=True)


def is_clear(entry: Match) -> bool:
    """Whether nobody has to look at the line before it is used."""
    return not (
        entry.line.doubt
        or entry.other_manufacturer
        or entry.status in (NO_MPN, AMBIGUOUS)
        or entry.in_bom == SEVERAL
    )


@transaction.atomic
def write(assembly, matches: list, user, update: bool) -> int:
    """
    Write the lines to the BOM without a user who accepts them in InvenTree. They must
    be clear and have a part. All or nothing, a ValueError says why.
    """
    session = (start_update if update else start_session)(assembly, matches, user)
    rows = list(session.rows.order_by("row_index"))
    for row in rows:
        if not row.validate(commit=True):
            raise ValueError(f"InvenTree refuses {row.data}: {row.errors}")
    session.refresh_from_db()
    session.check_complete()
    return len(rows)


@transaction.atomic
def _start(assembly, rows: list, user, update: bool):
    from importer.models import DataImportSession

    if not rows:
        raise ValueError("Nothing to import, the BOM has all lines already")

    # A BomItem has the same names, so InvenTree finds the columns
    table = io.StringIO()
    writer = csv.DictWriter(table, rows[0])
    writer.writeheader()
    writer.writerows(rows)

    session = DataImportSession.objects.create(
        data_file=ContentFile(table.getvalue().encode(), name="smartparts-bom.csv"),
        model_type="bomitem",
        user=user,
        field_overrides={"part": assembly.pk},
        update_records=update,
    )
    # By default InvenTree also compares the ID with names of parts
    session.column_mappings.filter(field="sub_part").update(lookup_field="pk")
    session.import_data()
    return session
