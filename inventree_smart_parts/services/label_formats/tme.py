"""QR code on TME bags: QTY:1 PN:WBP-302 PO:1/1 CPO:PO-1 MFR:X MPN:WBP-302 RoHS https://..."""

import re
from typing import Optional

from .base import BarcodeData, positive_int


def read(text: str) -> Optional[BarcodeData]:
    if not re.match(r"\s*QTY:\d+\s", text):
        return None
    fields = dict(re.findall(r"(?:^|\s)([A-Z]+):(\S+)", text))
    if "PN" not in fields:
        return None
    return BarcodeData(
        mpn=fields.get("MPN", ""),
        supplier_sku=fields["PN"],
        quantity=positive_int(fields["QTY"]),
        po_number=fields.get("CPO", ""),
        distributor="TME",
    )
