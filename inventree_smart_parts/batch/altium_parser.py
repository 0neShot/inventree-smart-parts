"""
Reads the columns of a BOM as Altium exports them, for services/bom_file.py.

The columns are found by their usual names. An export has the MPN either in a column of
its own or together with the manufacturer, such as "Murata GRM32ER61C476KE15L".
"""

import re
from dataclasses import dataclass
from typing import Tuple, Optional, Dict, List

# ---------------------------------------------------------------------------
#  Column alias tables  (first match wins, checked case-insensitively)
# ---------------------------------------------------------------------------

# MPN aliases in two tiers:
#   CLEAN    -> value is already a bare MPN, no extraction needed
#   COMBINED -> value is "Manufacturer MPN[, ]", extraction required
_MPN_ALIASES_CLEAN = [
    "manufacturer part number 1",
    "manufacturer part number",
    "mpn",
    "mfr part number",
    "mfr part no",
    "mfr pn",
]

_MPN_ALIASES_COMBINED = [
    "part number",
    "partnumber",
    "part no",
    "component",
]

_QTY_ALIASES = [
    "quantity",
    "qty",
    "menge",
    "anzahl",
    "count",
]

_MFR_ALIASES = [
    "manufacturer 1",
    "manufacturer",
    "hersteller",
    "mfr",
    "make",
]

_DESCRIPTION_ALIASES = [
    "description",
    "beschreibung",
    "comment",
    "notes",
]

_NAME_ALIASES = [
    "name",
    "value",
    "component value",
]

_DESIGNATOR_ALIASES = [
    "designator",
    "reference",
    "ref",
    "refdes",
]


# Values Altium inserts automatically that carry no real information
_JUNK_VALUES = {
    "unknown server",
    "unknown",
    "n/a",
    "na",
    "-",
    "",
}


# ---------------------------------------------------------------------------
#  Regex helpers
# ---------------------------------------------------------------------------
_TRAIL_RE = re.compile(r'[\s,\'"]+$')
_LEAD_RE = re.compile(r'^[\s,\'"]+')


def _clean(value: str) -> str:
    """Strip leading/trailing whitespace, commas, and quotes."""
    return _TRAIL_RE.sub("", _LEAD_RE.sub("", (value or "").strip())).strip()


# ---------------------------------------------------------------------------
#  Column map (internal)
# ---------------------------------------------------------------------------


def _first_match(lower_map: Dict[str, str], aliases: List[str]) -> Optional[str]:
    """Return the original header for the first matching alias, or None."""
    for alias in aliases:
        if alias in lower_map:
            return lower_map[alias]
    return None


@dataclass
class _ColumnMap:
    """Resolved mapping from raw CSV headers to canonical field names."""

    mpn_col: Optional[str] = None
    mpn_clean: bool = False  # True = bare MPN, False = combined format
    mfr_col: Optional[str] = None
    qty_col: Optional[str] = None
    desc_col: Optional[str] = None
    name_col: Optional[str] = None
    desig_col: Optional[str] = None


def _build_column_map(headers: List[str]) -> _ColumnMap:
    """Sniff headers and return a resolved column map."""
    lower_map: Dict[str, str] = {h.lower().strip(): h for h in headers}
    cm = _ColumnMap()

    # Try clean MPN aliases first (bare MPN column)
    for alias in _MPN_ALIASES_CLEAN:
        if alias in lower_map:
            cm.mpn_col = lower_map[alias]
            cm.mpn_clean = True
            break

    # Fallback to combined aliases
    if not cm.mpn_col:
        for alias in _MPN_ALIASES_COMBINED:
            if alias in lower_map:
                cm.mpn_col = lower_map[alias]
                cm.mpn_clean = False
                break

    cm.mfr_col = _first_match(lower_map, _MFR_ALIASES)
    cm.qty_col = _first_match(lower_map, _QTY_ALIASES)
    cm.desc_col = _first_match(lower_map, _DESCRIPTION_ALIASES)
    cm.name_col = _first_match(lower_map, _NAME_ALIASES)
    cm.desig_col = _first_match(lower_map, _DESIGNATOR_ALIASES)

    return cm


# ═══════════════════════════════════════════════════════════════════════════
#  Manufacturer and MPN in one column
# ═══════════════════════════════════════════════════════════════════════════


def extract_manufacturer_and_mpn(raw_pn: str) -> Tuple[str, str]:
    """
    Split a combined Altium "Part Number" field into (manufacturer, mpn).

    The MPN is the last word, everything before it is the manufacturer. A list of
    known names cannot be used for this: "Wurth" also fits "Wurth Electronics 7443"
    and would leave "Electronics" in the MPN. Of several parts the first one is used.

    Examples::

        "Murata GRM32ER61C476KE15L, "       -> ("Murata", "GRM32ER61C476KE15L")
        "Texas Instruments (TI) CD74HC4017" -> ("Texas Instruments", "CD74HC4017")
        "STM32F103C8T6"                     -> ("", "STM32F103C8T6")
    """
    cleaned = _clean(raw_pn)
    entry = ""
    for piece in cleaned.split(","):
        entry = f"{entry},{piece}" if entry else piece
        manufacturer, _, mpn = entry.strip().rpartition(" ")
        if any(char.isdigit() for char in mpn):
            break
    # An MPN can have a space as well, such as "43045 0412"
    if not _is_name(manufacturer) or not any(char.isdigit() for char in mpn):
        return ("", cleaned if manufacturer else mpn)
    return (clean_manufacturer(manufacturer), mpn)


def clean_manufacturer(name: str) -> str:
    """Remove a short form in brackets, as in "Texas Instruments (TI)"."""
    return _clean(re.sub(r"\s*\([^)]*\)\s*$", "", name))


def _is_name(text: str) -> bool:
    """Company names have letters and hardly any digits, such as "3M"."""
    return bool(re.search("[^\\W\\d]", text)) and len(re.findall(r"\d", text)) < 2
