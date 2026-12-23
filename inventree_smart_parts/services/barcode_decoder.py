"""
Barcode Decoder
===============
Reads the text of a scanned label. The formats live in label_formats/, one module
per format. tests/barcodes.json holds a sample of each.
"""

import re

from .label_formats import FORMATS
from .label_formats.base import BarcodeData

# A scanner set to German types for Windows. On a German Mac the same keys give
# other characters: "[)>06~" arrives as "{)\u00b006\u00b1", and "{a:1}" as
# "|a:1\u2260". fixLayout() in ui/barcode_input.js does the same.
_GERMAN_MAC = [
    (
        re.compile(r"\s*\{\)\u00b0"),
        str.maketrans({"{": "[", "\u00b0": ">", "\u00b1": "\x1d"}),
    ),
    (re.compile(r'\s*\|(?:"|[a-z]+:)'), str.maketrans({"|": "{", "\u2260": "}"})),
]


def fix_layout(text: str) -> str:
    """Undo wrong characters from a German scanner on a German Mac."""
    for start, characters in _GERMAN_MAC:
        if start.match(text):
            return text.translate(characters)
    return text


def parse_barcode(raw: str) -> BarcodeData:
    """Read a label with the first format that recognises it."""
    if not raw or not raw.strip():
        return BarcodeData(raw=raw or "")

    text = fix_layout(raw)
    for name, read in FORMATS.items():
        result = read(text)
        if result:
            break
    result.raw = raw
    result.source = result.source or name
    return result
