"""What a label format returns."""

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional


@dataclass
class BarcodeData:
    """Standardized barcode parse result."""

    mpn: str = ""
    quantity: Optional[int] = None
    batch: str = ""
    supplier_sku: str = ""
    po_number: str = ""
    raw: str = ""
    source: str = ""  # name of the label format, set by parse_barcode()
    distributor: Optional[str] = None

    def or_none(self) -> Optional["BarcodeData"]:
        """None if a general format found no field that makes it sure."""
        found = self.mpn or self.batch or self.quantity is not None
        return self if found else None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def positive_int(text: Optional[str]) -> Optional[int]:
    """The quantity in a field, or None if there is no usable one."""
    return int(text) or None if re.fullmatch(r"[0-9]{1,9}", text or "") else None
