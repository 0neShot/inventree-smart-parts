"""
MAT label (VDA 4992) from manufacturers such as WIMA.

It looks like a distributor label, but some fields mean something else: 30P is
RoHS, not a supplier SKU, and the quantity is written as Q750NAR000, which is
750 pieces with three decimals. The separator can be an @.
"""

import re
from typing import Optional

from .base import BarcodeData, positive_int


def read(text: str) -> Optional[BarcodeData]:
    if not re.match(r"\s*\[\)>[@\x1e]?06[@\x1d]", text):
        return None
    fields = {}
    for field in re.split(r"[@\x1d\x1e\x04]", text):
        match = re.match(r"(1P|1T|P|K|Q)(.+)", field)
        if match:
            fields.setdefault(match[1], match[2].strip())
    quantity = re.fullmatch(r"(\d+)NAR\d{3}", fields.get("Q", ""))
    if not quantity:
        return None
    return BarcodeData(
        mpn=fields.get("1P", ""),
        quantity=positive_int(quantity[1]),
        batch=fields.get("1T", ""),
        po_number=fields.get("K", ""),
    )
