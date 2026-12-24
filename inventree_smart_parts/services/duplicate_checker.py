"""
Duplicate Checker
=================
Detects existing parts in InvenTree by MPN matching.
Returns existing part info with options to update or skip.
"""

import logging
from typing import Optional, Dict, List
from dataclasses import dataclass

logger = logging.getLogger("inventree_smart_parts.services.duplicates")


@dataclass
class DuplicateResult:
    """Result of a duplicate check."""

    is_duplicate: bool = False
    existing_part_id: Optional[int] = None
    existing_part_name: str = ""
    existing_mpn: str = ""
    existing_manufacturer: str = ""
    match_type: str = ""  # 'exact_mpn', 'fuzzy_mpn', 'name_match'
    confidence: float = 0.0
    # The same MPN, but clearly a different part. See create_part_from_data.
    other_manufacturer: bool = False


def check_duplicate(mpn: str, manufacturer: str = "") -> DuplicateResult:
    """
    Check if a part with the given MPN already exists in InvenTree.

    Checks in order:
    1. Same MPN in the ManufacturerPart table, in any case
    2. Part named like the MPN, for parts without a manufacturer part
    3. Same MPN apart from packaging suffixes such as -TR

    A part that is clearly from another manufacturer than the given one only counts if
    there is no other, and has other_manufacturer set.
    A database error is raised: treating it as "no duplicate" would create one.
    """
    from company.models import ManufacturerPart
    from part.models import Part

    mpn = (mpn or "").strip()
    if not mpn:
        return DuplicateResult()
    wanted = (manufacturer or "").strip()

    def order(match):
        name = _name(match)
        return name.lower() != wanted.lower(), match.MPN != mpn, match.pk

    def from_matches(matches, match_type):
        for match in sorted(matches, key=order):
            yield DuplicateResult(
                is_duplicate=True,
                existing_part_id=match.part.pk,
                existing_part_name=match.part.name,
                existing_mpn=match.MPN,
                existing_manufacturer=_name(match),
                match_type=match_type,
                confidence=(
                    0.7
                    if match_type == "fuzzy_mpn"
                    else 1.0 if match.MPN == mpn else 0.95
                ),
                other_manufacturer=_is_other(wanted, [_name(match)]),
            )

    def from_names(parts):
        for part in parts:
            names = [_name(item) for item in part.manufacturer_parts.all()]
            is_other = _is_other(wanted, names)
            yield DuplicateResult(
                is_duplicate=True,
                existing_part_id=part.pk,
                existing_part_name=part.name,
                existing_mpn=part.name,
                existing_manufacturer=", ".join(names) if is_other else "",
                match_type="name_match",
                confidence=0.9,
                other_manufacturer=is_other,
            )

    base = strip_suffixes(mpn)
    candidates = ManufacturerPart.objects.select_related("part", "manufacturer")
    named = Part.objects.filter(name__iexact=mpn).order_by("pk")
    others = []
    for results in (
        from_matches(candidates.filter(MPN__iexact=mpn), "exact_mpn"),
        from_names(named.prefetch_related("manufacturer_parts__manufacturer")),
        from_matches(
            [
                match
                for match in candidates.filter(MPN__istartswith=base)
                if strip_suffixes(match.MPN) == base
            ],
            "fuzzy_mpn",
        ),
    ):
        for result in results:
            if not result.other_manufacturer:
                return result
            others.append(result)
    return others[0] if others else DuplicateResult()


def _name(manufacturer_part) -> str:
    company = manufacturer_part.manufacturer
    return company.name if company else ""


def _is_other(wanted: str, names: List[str]) -> bool:
    """Tell if a part is clearly from another manufacturer. Unknown ones are not."""
    from .company_merge import current_name
    from .order_check import same_manufacturer

    if not wanted or not names:
        return False
    wanted = current_name(wanted)
    return all(name and not same_manufacturer(name, wanted) for name in names)


def check_duplicates_batch(mpn_list: List[str]) -> Dict[str, DuplicateResult]:
    """
    Check multiple MPNs for duplicates in a single operation.

    Returns a dict mapping MPN -> DuplicateResult.
    """
    results = {}
    for mpn in mpn_list:
        results[mpn] = check_duplicate(mpn)
    return results


# Packaging and lead-free marks. What is left must still name one part, so "-1" or
# "-2" cannot be here: they are different parts in many series.
_SUFFIXES = ("-ND", "-TR", "-CT", "/NOPB", "-REEL", "-TUBE", "-BULK", "#PBF", "-PBF")


def strip_suffixes(mpn: str) -> str:
    """Strip common ordering suffixes from MPNs."""
    result = mpn.strip().upper()
    while suffix := next((s for s in _SUFFIXES if result.endswith(s)), None):
        if suffix == result:
            break
        result = result[: -len(suffix)]
    return result
