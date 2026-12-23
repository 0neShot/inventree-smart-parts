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


def check_duplicate(mpn: str, manufacturer: str = "") -> DuplicateResult:
    """
    Check if a part with the given MPN already exists in InvenTree.

    Checks in order:
    1. Same MPN in the ManufacturerPart table, in any case
    2. Part named like the MPN, for parts without a manufacturer part
    3. Same MPN apart from packaging suffixes such as -TR

    If several match, the one from the given manufacturer is preferred.
    A database error is raised: treating it as "no duplicate" would create one.
    """
    from company.models import ManufacturerPart
    from part.models import Part

    mpn = (mpn or "").strip()
    if not mpn:
        return DuplicateResult()

    def best(matches):
        wanted = (manufacturer or "").strip().lower()
        return min(
            matches,
            key=lambda match: (
                (match.manufacturer.name.lower() if match.manufacturer else "")
                != wanted,
                match.MPN != mpn,
                match.pk,
            ),
        )

    def result(match, match_type, confidence):
        return DuplicateResult(
            is_duplicate=True,
            existing_part_id=match.part.pk,
            existing_part_name=match.part.name,
            existing_mpn=match.MPN,
            existing_manufacturer=(
                match.manufacturer.name if match.manufacturer else ""
            ),
            match_type=match_type,
            confidence=confidence,
        )

    candidates = ManufacturerPart.objects.select_related("part", "manufacturer")

    if same := list(candidates.filter(MPN__iexact=mpn)):
        match = best(same)
        return result(match, "exact_mpn", 1.0 if match.MPN == mpn else 0.95)

    if part := Part.objects.filter(name__iexact=mpn).order_by("pk").first():
        return DuplicateResult(
            is_duplicate=True,
            existing_part_id=part.pk,
            existing_part_name=part.name,
            existing_mpn=part.name,
            match_type="name_match",
            confidence=0.9,
        )

    base = _strip_suffixes(mpn)
    similar = [
        match
        for match in candidates.filter(MPN__istartswith=base)
        if _strip_suffixes(match.MPN) == base
    ]
    if similar:
        return result(best(similar), "fuzzy_mpn", 0.7)

    return DuplicateResult()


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


def _strip_suffixes(mpn: str) -> str:
    """Strip common ordering suffixes from MPNs."""
    result = mpn.strip().upper()
    while suffix := next((s for s in _SUFFIXES if result.endswith(s)), None):
        if suffix == result:
            break
        result = result[: -len(suffix)]
    return result
