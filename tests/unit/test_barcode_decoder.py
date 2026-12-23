"""Barcode texts as a scanner delivers them, and what must be read from them.

Order and invoice numbers in the samples are made up.
"""

import pytest

from inventree_smart_parts.services.barcode_decoder import parse_barcode

GS, RS, EOT = "\x1d", "\x1e", "\x04"


def label(*fields: str, separator: str = GS) -> str:
    """Build an ISO/IEC 15434 label text from its fields."""
    return f"[)>{RS}06{separator}{separator.join(fields)}{RS}{EOT}"


DIGIKEY_1210L = (
    "P1210L005/90WR",
    "1P1210L005/90WR",
    "30P1210L005/90WR",
    "K",
    "1K10000001",
    "10K100000002",
    "9D06/07/23",
    "1TXSDDL1",
    "11K1",
    "4LTW",
    "Q20",
    "11ZPICK",
    "12Z10000003",
    "13Z999999",
    "20Z" + "0" * 85,
)


@pytest.mark.parametrize("separator", [GS, "~"])
def test_digikey_label_with_slash_in_mpn(separator):
    result = parse_barcode(label(*DIGIKEY_1210L, separator=separator))

    assert result.mpn == "1210L005/90WR"
    assert result.quantity == 20
    assert result.batch == "XSDDL1"


def test_mouser_label():
    result = parse_barcode(
        label("KPO-1", "14K011", "1PMC34063ADR", "Q3", "11K100000001", "4LMX", "1VTI")
    )

    assert result.mpn == "MC34063ADR"
    assert result.quantity == 3
    assert result.po_number == "PO-1"


@pytest.mark.parametrize("text", ["INV-SI722", '{"stockitem": 12}'])
def test_inventree_codes_are_not_read_as_mpn(text):
    assert parse_barcode(text).mpn == ""


def test_plain_text_is_read_as_mpn():
    assert parse_barcode("LM7805CT").mpn == "LM7805CT"
