"""A search gives the part that was searched, or none, at the right price."""

import pytest

from inventree_smart_parts.api_clients.base import PartData
from inventree_smart_parts.api_clients.element14 import Element14Client
from inventree_smart_parts.api_clients.mouser import MouserClient
from inventree_smart_parts.api_clients.tme import TMEClient
from inventree_smart_parts.services.data_merger import split_by_part


@pytest.mark.parametrize(
    "name, category",
    [
        (
            "ONSEMI - SS34 - Schottky-Gleichrichterdiode, 40 V",
            "Schottky-Gleichrichterdiode",
        ),
        ("MICROCHIP - SS34 - CAN CONTROLLER, 1MBPS", "CAN CONTROLLER"),
        ("Some other text - without the MPN, 1 A", ""),
        ("", ""),
    ],
)
def test_element14_category_is_in_the_name(name, category):
    """The API answers without a category, checked with a key on 2026-12-23."""
    raw = {"sku": "1", "translatedManufacturerPartNumber": "SS34", "displayName": name}
    part = Element14Client("key")._parse_part(raw, "SS34")
    assert part.category == category


def mouser(mpn, price="1.00 €"):
    client = MouserClient("key")
    part = {
        "ManufacturerPartNumber": mpn,
        "MouserPartNumber": f"595-{mpn}",
        "PriceBreaks": [{"Quantity": 1, "Price": price, "Currency": "EUR"}],
    }
    client._request = lambda *args, **kwargs: {"SearchResults": {"Parts": [part]}}
    return client


def element14(mpn):
    client = Element14Client("key")
    part = {"translatedManufacturerPartNumber": mpn, "sku": "1234567"}
    client._request = lambda *args, **kwargs: {
        "manufacturerPartNumberSearchReturn": {"products": [part]}
    }
    return client


def tme(*mpns):
    client = TMEClient("token", "secret")
    part = {"symbol": "TME-1", "manufacturer_symbols": list(mpns)}
    client._request_v2 = lambda method, path, params: (
        {"data": {"products": {"elements": [part]}}} if "search" in path else {}
    )
    return client


@pytest.mark.parametrize("client", [mouser, element14, tme])
def test_another_part_is_no_result(client):
    assert client("NE555P").search_by_mpn("LM358") is None
    assert client("LM358DR").search_by_mpn("LM358").mpn == "LM358DR"


@pytest.mark.parametrize(
    "client, number", [(mouser, "595-LM358DR"), (element14, "1234567"), (tme, "TME-1")]
)
def test_order_number_is_found(client, number):
    assert client("LM358DR").search_by_mpn(number).mpn == "LM358DR"


@pytest.mark.parametrize("client", [mouser, element14, tme])
def test_a_search_for_all_hits_keeps_other_parts(client):
    hits = client("NE555P").search("timer")

    assert [hit.mpn for hit in hits] == ["NE555P"]


def test_tme_gives_the_mpn_that_was_searched():
    assert tme("LM358D", "LM358DR").search_by_mpn("LM358DR").mpn == "LM358DR"


@pytest.mark.parametrize(
    "text, price",
    [
        ("$1.23", 1.23),
        ("0,123 €", 0.123),
        ("1.234,56 €", 1234.56),
        ("$1,234.56", 1234.56),
        ("1 234,56 €", 1234.56),
        ("¥1,234,567", 1234567),
        ("£5", 5),
    ],
)
def test_mouser_price(text, price):
    part = mouser("LM358", text).search_by_mpn("LM358")

    assert part.price_breaks[0].price == pytest.approx(price)


def results(**mpns):
    return [
        PartData(mpn=mpn, source=source, supplier_sku=f"{source}-1")
        for source, mpn in mpns.items()
    ]


@pytest.mark.parametrize(
    "searched, found, same",
    [
        ("LM358", {"mouser": "LM358DR", "lcsc": "LM358P"}, ["mouser"]),
        ("LM358P", {"mouser": "LM358PW", "lcsc": "LM358P"}, ["lcsc"]),
        ("lcsc-1", {"mouser": "XLCSC-12", "lcsc": "LM358P"}, ["lcsc"]),
        ("LT1763", {"mouser": "LT1763#PBF", "lcsc": "LT1763"}, ["mouser", "lcsc"]),
    ],
)
def test_only_the_same_part_is_merged(searched, found, same):
    kept, others = split_by_part(results(**found), searched, ["mouser", "lcsc"])

    assert [result.source for result in kept] == same
    assert len(kept) + len(others) == len(found)
