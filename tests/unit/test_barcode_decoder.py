"""Barcode texts as a scanner delivers them, and what must be read from them.

Order and invoice numbers in the samples are made up.

"Real scan" samples come from other open source projects: Würth from
Kamaar/inventree-wurth-barcode, Mouser and LCSC from
Stefanhg/SupplierBarcodeAnalyzer, LCSC and TME from Part-DB/Part-DB-server.
"""

import json
from pathlib import Path

import pytest

from inventree_smart_parts.services.barcode_decoder import parse_barcode

SAMPLES = json.loads((Path(__file__).parents[1] / "barcodes.json").read_text())


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda sample: sample["name"])
def test_barcode(sample):
    result = parse_barcode(sample["text"]).to_dict()

    assert {key: result[key] for key in sample["expected"]} == sample["expected"]
