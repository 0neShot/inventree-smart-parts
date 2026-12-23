"""Fields with identifiers, separated by spaces: 1PLM7805CT Q100 1TAB12"""

import re
from typing import Optional

from .base import BarcodeData, positive_int


def read(text: str) -> Optional[BarcodeData]:
    fields = {}
    for key, value in re.findall(r"(?:^|\s)(1P|30P|1T|P|K|Q(?=\d))(\S+)", text):
        fields.setdefault(key, value)
    # Many MPNs start with P, Q or K. One such field alone is no label.
    if len(fields) < 2 and "1P" not in fields:
        return None

    quantity = re.match(r"\d*", fields.get("Q", "")).group()
    reference = fields.get("P", "")
    return BarcodeData(
        mpn=fields.get("1P") or reference,
        quantity=positive_int(quantity),
        batch=fields.get("1T", ""),
        supplier_sku=fields.get("30P") or (reference if "1P" in fields else ""),
        po_number=fields.get("K", ""),
    ).or_none()
