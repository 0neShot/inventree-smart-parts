"""The DigiKey client against an answer in the format of the API, version 4.

The answer is made up from the documented fields, not recorded.
"""

import json
from pathlib import Path

import pytest

from inventree_smart_parts.api_clients.digikey import DigiKeyClient

ANSWER = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "digikey_search.json").read_text()
)


@pytest.fixture
def client(monkeypatch):
    client = DigiKeyClient("id", "secret", currency="EUR")
    monkeypatch.setattr(client, "_authenticate", lambda: None)
    monkeypatch.setattr(client, "_request", lambda *args, **kwargs: ANSWER)
    return client


def test_part_data(client):
    part = client.search_by_mpn("LM358")

    assert part.mpn == "LM358DR"  # what DigiKey found, not what was searched
    assert part.confidence < 1
    assert part.manufacturer == "Texas Instruments"
    assert part.description == "General Purpose Amplifier 2 Circuit 8-SOIC"
    assert part.image_url == "https://media.example.com/lm358.jpg"
    assert part.datasheet_url == "https://media.example.com/lm358.pdf"
    assert part.category == "Integrated Circuits (ICs) > Linear"
    assert part.package == "8-SOIC"
    assert part.stock_available == 1200


def test_order_number_belongs_to_the_prices(client):
    part = client.search_by_mpn("LM358DR")

    assert part.supplier_sku == "296-TEST-2-ND"
    assert part.minimum_order_qty == 2500
    assert [p.quantity for p in part.price_breaks] == [2500]


def test_parameters_without_a_value_are_left_out(client):
    part = client.search_by_mpn("LM358DR")

    assert "Output Type" not in [p.name for p in part.parameters]


def test_part_is_found_by_its_digikey_number(client):
    for number in ("296-TEST-2-ND", "296-test-6-nd"):  # reel and Digi-Reel
        part = client.search_by_mpn(number)

        assert part.mpn == "LM358DR"
        assert part.is_exactly(number)
    assert not part.is_exactly("LM358")


def test_another_part_is_no_result(client):
    assert client.search_by_mpn("BQ24075RGTR") is None


def test_all_hits_once(client):
    numbers = [hit.supplier_sku for hit in client.search("amplifier")]

    assert "296-TEST-2-ND" in numbers
    assert len(numbers) == len(set(numbers))
