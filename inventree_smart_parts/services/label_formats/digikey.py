"""
DigiKey labels whose separators were lost.

Their fixed layout makes them unambiguous, unlike other labels without
separators. With separators, ansi.py reads them.
"""

import re
from typing import Optional

from .ansi_stripped import label_body
from .base import BarcodeData, positive_int

_DIGIKEY_STRIPPED_RE = re.compile(
    r"P.*?1P(?P<mpn>.+?)30P(?P<sku>.*?)K.*?1K\d+10K\d+.*?"
    r"1T(?P<batch>.*)11K\d+4L[A-Z]{0,2}Q(?P<quantity>\d+)11ZPICK"
)


def read(text: str) -> Optional[BarcodeData]:
    body = label_body(text)
    if not body or len(body) > 500:  # keeps the pattern fast for any input
        return None
    match = _DIGIKEY_STRIPPED_RE.match(body)
    if not match:
        return None
    # The end of the SKU is only clear with DigiKey's usual ending. The order
    # reference behind it cannot be told apart.
    sku = re.match(r".+?-ND(?=K)", body[match.start("sku") :])
    return BarcodeData(
        mpn=match["mpn"],
        quantity=positive_int(match["quantity"]),
        batch=match["batch"],
        supplier_sku=sku.group() if sku else "",
        distributor="DigiKey",
    )
