"""Fields with identifiers, separated by spaces: 1PLM7805CT Q100 1TAB12"""

import re
from typing import Optional

from .base import BarcodeData


def read(raw: str) -> Optional[BarcodeData]:
    result = BarcodeData()
    m1p = re.search(r"(?:^|\s)1P([^\s]+)", raw)
    if m1p and not result.mpn:
        result.mpn = m1p.group(1)

    m30p = re.search(r"(?:^|\s)30P([^\s]+)", raw)
    if m30p and not result.supplier_sku:
        result.supplier_sku = m30p.group(1)

    mp = re.search(r"(?:^|\s)P([^\s]+)", raw)
    if mp:
        if not result.mpn:
            result.mpn = mp.group(1)
        elif not result.supplier_sku:
            result.supplier_sku = mp.group(1)

    if result.quantity is None:
        mq = re.search(r"(?:^|\s)Q(\d+)", raw)
        if mq:
            try:
                result.quantity = int(mq.group(1))
            except ValueError:
                pass

    if not result.batch:
        m1t = re.search(r"(?:^|\s)1T([^\s]+)", raw)
        if m1t:
            result.batch = m1t.group(1)

    if not result.po_number:
        mk = re.search(r"(?:^|\s)K(\S+)", raw)
        if mk:
            result.po_number = mk.group(1)

    # "30P06" alone is more likely an MPN than a supplier SKU
    return result.or_none()
