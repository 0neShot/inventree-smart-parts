"""
Label formats
=============
One module per format, each with a function read(text). It returns BarcodeData,
or None if the text is in another format.

To add a format:
  1. Add a scanned text and the expected result to tests/barcodes.json.
  2. Write a module with read(). lcsc.py is a short example.
  3. Add it to FORMATS.

Nothing else has to change. The browser sends every scan to the server and shows
the name from FORMATS as the source.
"""

from . import (
    ansi,
    ansi_stripped,
    digikey,
    lcsc,
    mat,
    plain,
    spaced,
    tme,
    vishay,
)

# The first format that recognises the text wins, so exact formats come first.
FORMATS = {
    "LCSC": lcsc.read,
    "TME": tme.read,
    "MAT label": mat.read,
    "2D label": ansi.read,
    "DigiKey": digikey.read,
    "2D label without separators": ansi_stripped.read,
    "Vishay": vishay.read,
    "Fields with spaces": spaced.read,
    "Plain text": plain.read,
}
