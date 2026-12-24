"""Requests to the distributors are counted, and a reached limit never blocks."""

from unittest.mock import MagicMock

import pytest

from inventree_smart_parts.api_clients import base, usage
from inventree_smart_parts.api_clients.base import ApiLimitError
from inventree_smart_parts.api_clients.digikey import DigiKeyClient
from inventree_smart_parts.api_clients.mouser import MouserClient
from inventree_smart_parts.api_clients.tme import TMEClient


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """The seconds that the clients wanted to wait. Nothing is left from other tests."""
    usage.take()
    waited = []
    monkeypatch.setattr(base.time, "sleep", waited.append)
    monkeypatch.setattr(base.RateLimit, "wait", lambda self: None)
    return waited


def answer(body, status=200, retries=0, **headers):
    response = MagicMock(status_code=status, text=str(body))
    response.headers = {name.replace("_", "-"): text for name, text in headers.items()}
    response.json.return_value = body
    response.raw.retries.history = [None] * retries
    if status >= 400:
        response.raise_for_status.side_effect = base.requests.HTTPError(
            f"{status} error", response=response
        )
    return response


def mouser(*answers):
    client = MouserClient("key")
    client.session = MagicMock()
    client.session.request.side_effect = answers
    return client


def digikey(*answers):
    client = DigiKeyClient("id", "secret")
    client.session = MagicMock()
    client.session.post.return_value = answer({"access_token": "token"})
    client.session.request.side_effect = answers
    return client


def test_requests_and_retries_are_counted():
    client = mouser(answer({}), answer({}, retries=2))
    client.search("LM358")
    client.search("LM358")
    assert usage.take()["mouser"]["requests"] == 4
    assert usage.take() == {}


def test_all_requests_of_tme_are_counted():
    client = TMEClient("token", "secret")
    client.session = MagicMock()
    client.session.post.return_value = answer({"access_token": "token"})
    client.session.request.return_value = answer({"status": "OK", "data": {}})
    client._request_v2("GET", "/products/search")
    client._request_v2("GET", "/products/prices")
    assert usage.take()["tme"]["requests"] == 2


def test_numbers_of_the_distributor():
    ok = answer({}, X_RateLimit_Limit="1000", X_RateLimit_Remaining="432")
    digikey(ok).search("LM358")
    seen = usage.take()["digikey"]
    assert (seen["limit"], seen["remaining"]) == (1000, 432)


def test_daily_limit_ends_at_once(pauses):
    full = answer(
        {"ErrorMessage": "Daily Ratelimit exceeded"},
        429,
        Retry_After="7200",
        X_RateLimit_Remaining="0",
    )
    with pytest.raises(ApiLimitError, match="daily limit.*about 2 hours"):
        digikey(full).search("LM358")
    assert pauses == []
    seen = usage.take()["digikey"]
    assert seen["reached"] and seen["until"] - seen["time"] == 7200


def test_mouser_reports_its_limit_with_403(pauses):
    body = {"Errors": [{"Code": "TooManyRequests", "Message": "Maximum calls per day"}]}
    with pytest.raises(ApiLimitError, match="daily limit"):
        mouser(answer(body, 403)).search("LM358")
    assert usage.take()["mouser"]["reached"]


def test_a_wrong_key_is_no_limit():
    with pytest.raises(base.ApiHttpError, match="403"):
        mouser(answer({"Errors": [{"Code": "InvalidKey"}]}, 403)).search("LM358")
    assert not usage.take()["mouser"]["reached"]


def test_short_limit_is_tried_once_more(pauses):
    busy = answer({"ErrorMessage": "BurstLimit exceeded"}, 429, Retry_After="4")
    digikey(busy, answer({})).search("LM358")
    assert pauses == [4]
    seen = usage.take()["digikey"]
    assert seen["requests"] == 2 and not seen["reached"]

    with pytest.raises(ApiLimitError, match="too many requests"):
        digikey(busy, busy).search("LM358")
