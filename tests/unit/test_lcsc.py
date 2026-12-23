"""The LCSC client against a recorded answer. No request leaves the machine."""

import json
from pathlib import Path

import pytest

from inventree_smart_parts.api_clients.base import ApiError
from inventree_smart_parts.api_clients.lcsc import LCSCClient

ANSWER = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "lcsc_search.json").read_text()
)
GONE = {"code": 404, "msg": "The static resource is unavailable.", "result": None}


@pytest.fixture
def client(monkeypatch):
    """A client whose requests are answered like LCSC does: other paths are gone."""
    client = LCSCClient()

    def answer(method, url, **kwargs):
        return ANSWER if url.endswith("/product/query/list") else GONE

    monkeypatch.setattr(client, "_request", answer)
    return client


def test_part_data(client):
    part = client.search_by_mpn("0402WGF1002TCE")

    assert part.mpn == "0402WGF1002TCE"
    assert part.manufacturer == "UNI-ROYAL"
    assert part.supplier_sku == "C25744"
    assert part.package == "0402"
    assert ("Resistance", "10kΩ") in [(p.name, p.value) for p in part.parameters]
    assert part.price_breaks[0].quantity == 100
    assert "900x900" in part.image_url


def test_part_is_found_by_its_lcsc_number(client):
    part = client.search_by_mpn("C25744")

    assert part.mpn == "0402WGF1002TCE"


def test_another_part_is_no_result(client):
    assert client.search_by_mpn("BQ24075RGTR") is None


def test_all_hits(client):
    hits = client.search("resistor 10k")

    assert len(hits) == len(ANSWER["result"]["dataList"])
    assert "C25744" in [hit.supplier_sku for hit in hits]


def test_changed_api_is_an_error(client, monkeypatch):
    monkeypatch.setattr(client, "_request", lambda *args, **kwargs: GONE)

    with pytest.raises(ApiError):
        client.search_by_mpn("0402WGF1002TCE")
    assert client.test_connection()["success"] is False


def test_description_when_the_main_field_is_empty(client):
    raw = {"productCode": "C15464", "productDescEn": None, "productIntroEn": "Charger"}

    assert client._parse_part(raw, "BQ24075RGTR").description == "Charger"
