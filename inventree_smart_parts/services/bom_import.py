"""
Prepares a BOM file for InvenTree's own importer.

The importer needs parts that exist, and it cannot read Altium files. SmartParts
finds the part for each line and starts an import session with them. The user checks
the rows there. A line without a clear part has no part in the session either, so
InvenTree asks for it.
"""

import csv
import io
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.db import transaction

from .bom_file import Line
from .duplicate_checker import check_duplicate
from .order_check import same_manufacturer

# What is known about the part of a line
FOUND = "found"
MISSING = "missing"  # can be created from the distributors
AMBIGUOUS = "ambiguous"  # several parts have this MPN
NO_MPN = "no_mpn"


@dataclass
class Match:
    line: Line
    status: str
    part: object = None
    other_manufacturer: str = ""  # of the part, if it is not the one of the file
    in_bom: bool = False


def match(assembly, lines: list) -> list:
    """Find the part for each line."""
    in_bom = set(assembly.bom_items.values_list("sub_part", flat=True))
    matches = [_match(line) for line in lines]
    for item in matches:
        item.in_bom = bool(item.part) and item.part.pk in in_bom
    return matches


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
        and same_manufacturer(item.manufacturer.name, line.manufacturer)
    ]
    parts = {item.part_id: item for item in fitting or same}
    if len(parts) > 1:
        return Match(line, AMBIGUOUS)
    if parts:
        item = next(iter(parts.values()))
        other = "" if fitting or not line.manufacturer else item.manufacturer.name
        return Match(line, FOUND, item.part, other)

    # The same check that keeps an import from creating the part a second time
    known = check_duplicate(line.mpn, line.manufacturer)
    if known.is_duplicate:
        return Match(line, FOUND, Part.objects.get(pk=known.existing_part_id))
    return Match(line, MISSING)


@transaction.atomic
def start_session(assembly, matches: list, user):
    """Create a session of InvenTree's importer in which the rows can be checked."""
    from importer.models import DataImportSession

    # A BomItem has the same names, so InvenTree finds the columns
    table = io.StringIO()
    writer = csv.writer(table)
    writer.writerow(["sub_part", "raw_amount", "reference", "note"])
    for item in matches:
        line = item.line
        known = [line.mpn, line.manufacturer, line.description]
        writer.writerow(
            [
                item.part.pk if item.part else "",
                line.amount,
                ", ".join(line.references),
                # Otherwise nobody could tell which part is wanted
                "" if item.part else ", ".join(filter(None, known))[:500],
            ]
        )

    session = DataImportSession.objects.create(
        data_file=ContentFile(table.getvalue().encode(), name="smartparts-bom.csv"),
        model_type="bomitem",
        user=user,
        field_overrides={"part": assembly.pk},
    )
    # By default InvenTree also compares the ID with names of parts
    session.column_mappings.filter(field="sub_part").update(lookup_field="pk")
    session.import_data()
    return session
