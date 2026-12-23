"""QR code on LCSC bags: {pbn:PICK1,on:SO1,pc:C312270,pm:ST-1-102,qty:2,...}"""

import re
from typing import Optional

from .base import BarcodeData, positive_int


def read(text: str) -> Optional[BarcodeData]:
    label = re.fullmatch(r"\s*\{(\w+:.*)\}\s*", text)
    if not label:
        return None
    # An MPN can contain a comma
    fields = dict(part.split(":", 1) for part in re.split(r",(?=\w+:)", label[1]))
    if not re.fullmatch(r"C\d+", fields.get("pc", "")):
        return None
    return BarcodeData(
        mpn=fields.get("pm", ""),
        supplier_sku=fields["pc"],
        quantity=positive_int(fields.get("qty")),
        distributor="LCSC",
    )
