"""The currency of a price has to be the one the distributor used."""

import pytest

from inventree_smart_parts.api_clients.digikey import DigiKeyClient
from inventree_smart_parts.api_clients.element14 import Element14Client


@pytest.mark.parametrize(
    "store, currency",
    [
        ("uk.farnell.com", "GBP"),
        ("de.farnell.com", "EUR"),
        ("www.newark.com", "USD"),
        ("canada.newark.com", "CAD"),
        ("au.element14.com", "AUD"),
        ("WWW.Newark.com ", "USD"),
    ],
)
def test_element14_currency_follows_the_store(store, currency):
    # The API does not name the currency
    raw = {"sku": "1", "prices": [{"from": 1, "to": 9, "cost": 0.5}]}

    part = Element14Client("key", store)._parse_part(raw, "LM358")

    assert [price.currency for price in part.price_breaks] == [currency]


def test_element14_gives_no_price_for_an_unknown_store():
    raw = {"sku": "1", "prices": [{"from": 1, "to": 9, "cost": 0.5}]}

    part = Element14Client("key", "example.com")._parse_part(raw, "LM358")

    assert part.price_breaks == []


def digikey_search(monkeypatch, client, answer):
    """Search with a fixed answer. Returns the part and the headers sent."""
    sent = {}

    def request(method, url, headers=None, **kwargs):
        sent.update(headers)
        return answer

    monkeypatch.setattr(client, "_authenticate", lambda: None)
    monkeypatch.setattr(client, "_request", request)
    return client.search_by_mpn("LM358"), sent


PRODUCT = {
    "ManufacturerProductNumber": "LM358",
    "ProductVariations": [
        {"StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 0.5}]}
    ],
}


@pytest.mark.parametrize(
    "currency, site", [("GBP", "UK"), ("EUR", "DE"), ("USD", "US"), ("CAD", "CA")]
)
def test_digikey_is_asked_for_the_currency(monkeypatch, currency, site):
    client = DigiKeyClient("id", "secret", currency=currency)

    part, sent = digikey_search(monkeypatch, client, {"Products": [PRODUCT]})

    assert sent["X-DIGIKEY-Locale-Site"] == site
    assert sent["X-DIGIKEY-Locale-Currency"] == currency
    assert part.price_breaks[0].currency == currency


def test_digikey_answers_in_another_currency(monkeypatch):
    client = DigiKeyClient("id", "secret", currency="GBP")
    answer = {"Products": [PRODUCT], "SearchLocaleUsed": {"Currency": "USD"}}

    part, _ = digikey_search(monkeypatch, client, answer)

    assert part.price_breaks[0].currency == "USD"


def test_currency_without_a_digikey_site_falls_back_to_usd(monkeypatch):
    client = DigiKeyClient("id", "secret", currency="ISK")

    part, sent = digikey_search(monkeypatch, client, {"Products": [PRODUCT]})

    assert sent["X-DIGIKEY-Locale-Site"] == "US"
    assert part.price_breaks[0].currency == "USD"
