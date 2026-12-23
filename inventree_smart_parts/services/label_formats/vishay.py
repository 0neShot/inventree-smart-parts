"""
Vishay reels: fixed columns without identifiers.

The label has no reliable MPN, so the user has to enter it.
"""

import re
from typing import Optional

from .base import BarcodeData, positive_int

# macOS can turn the double spaces into periods when the scan goes into a text
# field.
_VISHAY_RE = re.compile(
    r"^.*?[A-Z0-9]{10}\d\d/\d\d/\d\d[\s.]+\d{3}[\s.]+"
    r"(?P<batch>[A-Z0-9]+)[\s.]+(?P<quantity>\d{1,9})\.000[\s.]+\d{8}(?!\d)"
)


def read(text: str) -> Optional[BarcodeData]:
    match = _VISHAY_RE.match(text) if len(text) <= 500 else None
    if not match:
        return None
    return BarcodeData(quantity=positive_int(match["quantity"]), batch=match["batch"])
