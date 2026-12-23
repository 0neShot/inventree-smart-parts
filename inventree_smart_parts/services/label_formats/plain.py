"""Everything else: the whole text is the MPN, so that a scan is never lost."""

import re
from typing import Optional

from .base import BarcodeData

INVENTREE = "InvenTree code"


def read(text: str) -> Optional[BarcodeData]:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", text).strip()
    # Codes that InvenTree prints itself
    if re.fullmatch(r"\{.*\}|INV-.*", cleaned):
        return BarcodeData(source=INVENTREE)
    if len(cleaned) > 80 or re.search(r"\s{2}", cleaned):
        return BarcodeData(source="Unknown code")  # certainly no MPN
    return BarcodeData(mpn=cleaned)
