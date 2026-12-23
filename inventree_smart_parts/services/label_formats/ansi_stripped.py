"""
Labels whose separators were lost, because the scanner does not send them.

Values end at the next strong identifier. Unclear quantities stay empty.
"""

import re
from typing import Optional

from .base import BarcodeData

# DI definition table: (prefix, resultKey, isStrong)
DI_TABLE = [
    ("30P", "supplier_sku", True),
    ("QTY", "quantity", True),
    ("1K", "po_number", True),
    ("1P", "mpn", True),
    ("1T", "batch", True),
    ("1S", None, True),
    ("2S", None, True),
    ("3S", None, True),
    ("4L", None, True),
    ("6D", None, True),
    ("9D", None, False),
    ("PN", "reference", False),
    ("PO", "po_number", False),
    ("QT", "quantity", False),
    ("BT", "batch", False),
    ("BX", None, False),
    ("DC", None, False),
    ("LT", "batch", False),
    ("RV", None, False),
    ("K", "po_number", False),
    ("Q", "quantity", False),
    ("P", "reference", False),
    ("V", None, False),
    ("S", None, False),
]

# Data identifiers that can follow a quantity directly when the scanner sends no
# separators.
_DI_AFTER_QUANTITY = (
    "30P|1P|1T|1K|10K|11K|14K|1S|2S|3S|4L|6D|9D|10D|16D|11Z|12Z|13Z|20Z"
)

# "BQ24075RGTR" contains Q and digits, but no quantity: no identifier follows.
_STRONG_BOUNDARY_RE = re.compile(
    r"(?=30P|QTY|1[PTKSE]|2S|3S|4L|6D" rf"|Q\d+(?:{_DI_AFTER_QUANTITY}|[^0-9A-Z]|$)|$)"
)


def _quantity_digits(digits: str, rest: str) -> str:
    """
    Split a quantity from the identifier that follows without a separator.

    In "Q311K1" the quantity is 3 (then 11K) or 31 (then 1K). Returns "" in such
    a case, because a wrong quantity is worse than none.
    """
    if len(digits) > 9:
        return ""
    if not rest or not rest[0].isalpha():
        return digits
    text = digits + rest[0]
    splits = {
        text[: -len(di)]
        for di in _DI_AFTER_QUANTITY.split("|")
        if text.endswith(di) and len(text) > len(di)
    }
    if not splits:
        return digits
    return splits.pop() if len(splits) == 1 else ""


def label_body(text: str) -> str:
    """The text behind the label header, or "" if it has no header."""
    text = re.sub(r"[\x00-\x1f]", "", text)
    match = re.match(r"^\[?\)?>?\s*\[\)>(?:05|06)", text)
    return text[match.end() :] if match else ""


def read(text: str) -> Optional[BarcodeData]:
    body = label_body(text)
    pos = 0
    match_count = 0
    fields = {}

    while pos < len(body):
        matched = False

        for prefix, key, is_strong in DI_TABLE:
            if len(body) - pos < len(prefix):
                continue
            if body[pos : pos + len(prefix)] != prefix:
                continue

            # Single-char DI validation
            if len(prefix) == 1:
                if prefix == "Q":
                    if pos + 1 >= len(body) or not body[pos + 1].isdigit():
                        continue
                elif prefix in ("K", "P"):
                    if pos > 0 and body[pos - 1].isalnum():
                        continue
                else:
                    continue

            # Weak 2-char DI validation
            if not is_strong and len(prefix) == 2:
                if pos > 0 and body[pos - 1].isalnum():
                    continue

            after = body[pos + len(prefix) :]
            value = ""

            if key == "quantity":
                digits = re.match(r"\d*", after).group()
                quantity = _quantity_digits(digits, after[len(digits) :])
                value = quantity or digits
                if digits and key not in fields:
                    fields[key] = int(quantity or 0) or None
            else:
                bm = _STRONG_BOUNDARY_RE.search(after)
                if bm and bm.start() > 0:
                    value = after[: bm.start()]
                elif bm and bm.start() == 0:
                    value = ""
                else:
                    value = after

                if value and key and key not in fields:
                    fields[key] = value.strip()

            pos += len(prefix) + len(value)
            match_count += 1
            matched = True
            break

        if not matched:
            pos += 1

    if match_count < 2:
        return None
    return BarcodeData(
        mpn=fields.get("mpn") or fields.get("reference", ""),
        quantity=fields.get("quantity"),
        batch=fields.get("batch", ""),
        supplier_sku=fields.get("supplier_sku", ""),
        po_number=fields.get("po_number", ""),
    )
