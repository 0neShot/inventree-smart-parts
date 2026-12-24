"""Addresses from distributors, as InvenTree accepts them."""

import logging
from dataclasses import replace
from typing import Optional
from urllib.parse import quote

from ..api_clients.base import PartData

logger = logging.getLogger("inventree_smart_parts.services.links")


def usable(address: Optional[str]) -> str:
    """Return the address, repaired if possible, or "" if InvenTree would refuse it."""
    from django.core.exceptions import ValidationError
    from InvenTree.validators import AllowedURLValidator

    address = (address or "").strip()
    if not address:
        return ""
    if address.startswith("//"):
        address = f"https:{address}"
    elif "://" not in address:
        address = f"https://{address}"
    # Spaces and other characters that must be encoded. What is encoded stays so.
    repaired = quote(address, safe="%/:?#[]@!$&'()*+,;=~")
    try:
        AllowedURLValidator()(repaired)
    except ValidationError:
        logger.warning(f"Left out an address that is not valid: {address[:200]}")
        return ""
    return repaired


def with_usable_links(data: PartData) -> PartData:
    """
    Return a copy whose links can be saved, because a link must not stop a part.

    If the datasheet has no usable address, that of the next distributor is taken.
    """
    raw = dict(data.raw_data or {})
    others = [entry.get("url") for entry in raw.get("source_datasheet_urls") or []]
    datasheets = (usable(address) for address in (data.datasheet_url, *others))
    if raw.get("supplier_data"):
        raw["supplier_data"] = [
            {**entry, "supplier_url": usable(entry.get("supplier_url"))}
            for entry in raw["supplier_data"]
        ]
    return replace(
        data,
        datasheet_url=next(filter(None, datasheets), ""),
        supplier_url=usable(data.supplier_url),
        raw_data=raw,
    )
