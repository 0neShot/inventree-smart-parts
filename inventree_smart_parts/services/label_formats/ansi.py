"""
Labels with separators between the fields (ANSI MH10.8.2, ISO/IEC 15434).

Used by DigiKey, Mouser and many others. Scanners send the separators in
different ways.
"""

import re
from typing import List, Optional

from .base import BarcodeData

GS = "\x1d"  # ASCII 29 – Group Separator
RS = "\x1e"  # ASCII 30 – Record Separator
EOT = "\x04"  # ASCII 4  – End Of Transmission

# Alternative representations scanner wedges emit
GS_SUBSTITUTES = [
    (re.compile(r"\{GS\}", re.IGNORECASE), GS),
    (re.compile(r"\[GS\]", re.IGNORECASE), GS),
    (re.compile(r"\u241d"), GS),
    (re.compile(r"\|(?=[1-9A-Z])"), GS),
    (re.compile(r"~(?=[1-9A-Z])"), GS),
]

RS_SUBSTITUTES = [
    (re.compile(r"\{RS\}", re.IGNORECASE), RS),
    (re.compile(r"\[RS\]", re.IGNORECASE), RS),
    (re.compile(r"\u241e"), RS),
]

HAS_GS_RE = re.compile(
    r"[\x1d\u241d]|(?:\{GS\}|\[GS\]|~(?=[1-9A-Z])|\|(?=[1-9A-Z]))", re.IGNORECASE
)


def _extract_fields(fields: List[str], result: BarcodeData):
    """Populate BarcodeData according to ANSI MH10.8.2 DI assignments."""
    reference = ""
    for f in fields:
        t = f.strip()
        if not t:
            continue

        if t in ("[)>", "06", "05") or t.startswith("[)>"):
            continue

        # 1P -> MPN
        if len(t) > 2 and t.startswith("1P"):
            if not result.mpn:
                result.mpn = t[2:].strip()
            continue

        # 30P -> Supplier SKU
        if len(t) > 3 and t.startswith("30P"):
            if not result.supplier_sku:
                result.supplier_sku = t[3:].strip()
            continue

        # P -> Customer reference, often the MPN
        if len(t) > 1 and t.startswith("P") and not t.startswith("PO"):
            reference = reference or t[1:].strip()
            continue

        # Q -> Quantity
        if len(t) > 1 and t.startswith("Q") and t[1].isdigit():
            try:
                q = int(t[1:])
                if q > 0 and result.quantity is None:
                    result.quantity = q
            except ValueError:
                pass
            continue

        # 1T -> Lot / Batch
        if len(t) > 2 and t.startswith("1T"):
            if not result.batch:
                result.batch = t[2:].strip()
            continue

        # K -> PO
        if len(t) > 1 and t.startswith("K") and not t[1].isspace():
            if not result.po_number:
                result.po_number = t[1:].strip()
            continue

    # Only 1P is always the MPN. P can be the customer's own number.
    if not result.mpn:
        result.mpn = reference
    elif not result.supplier_sku:
        result.supplier_sku = reference


def read(raw: str) -> Optional[BarcodeData]:
    has_header = "[)>" in raw or raw.startswith("\x05\x06")
    has_gs = bool(HAS_GS_RE.search(raw))
    if not has_header and not has_gs:
        return None

    norm = raw
    for pattern, replacement in GS_SUBSTITUTES:
        norm = pattern.sub(replacement, norm)
    for pattern, replacement in RS_SUBSTITUTES:
        norm = pattern.sub(replacement, norm)
    norm = re.sub(r"\{EOT\}|\u2404", EOT, norm, flags=re.IGNORECASE)

    fields = [f.strip() for f in re.split(r"[\x1d\x1e\x04]", norm) if f.strip()]
    if len(fields) < 2:
        return None

    result = BarcodeData()
    _extract_fields(fields, result)
    return result.or_none()
