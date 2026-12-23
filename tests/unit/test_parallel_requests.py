"""Searches that run at the same time share a login and keep to the limits."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest

from inventree_smart_parts.api_clients import base
from inventree_smart_parts.api_clients.base import ApiError, RateLimit
from inventree_smart_parts.api_clients.digikey import DigiKeyClient
from inventree_smart_parts.api_clients.element14 import Element14Client
from inventree_smart_parts.api_clients.mouser import MouserClient
from inventree_smart_parts.api_clients.tme import TMEClient


@pytest.fixture
def clock(monkeypatch):
    """Stands for the time, which passes only when someone sleeps."""
    time = MagicMock()
    time.now = 100.0
    time.waits = []
    time.monotonic.side_effect = lambda: time.now
    time.sleep.side_effect = time.waits.append
    monkeypatch.setattr(base, "time", time)
    return time


def answer(body, status=200):
    response = MagicMock(status_code=status)
    response.json.return_value = body
    if status >= 400:
        response.raise_for_status.side_effect = base.requests.HTTPError(
            f"{status} error", response=response
        )
    return response


def test_requests_after_the_burst_wait_for_their_turn(clock):
    limit = RateLimit(seconds=3, burst=2)
    for _ in range(4):
        limit.wait()
    assert clock.waits == [3, 6]  # nobody has slept, so the turns add up

    clock.now += 60
    for _ in range(3):
        limit.wait()
    assert clock.waits == [3, 6, 3]


def test_mouser_gets_at_most_30_requests_in_a_minute(clock):
    client = MouserClient("key")
    client.session = MagicMock()
    client.session.request.return_value = answer({"SearchResults": {"Parts": []}})
    for _ in range(40):
        client.search("LM358")

    turns = [0] * (40 - len(clock.waits)) + clock.waits
    assert sum(turn < 60 for turn in turns) <= 30


@pytest.mark.parametrize(
    "client, token",
    [
        (DigiKeyClient("id", "secret"), {"access_token": "a", "expires_in": 600}),
        (TMEClient("token", "secret"), {"access_token": "a", "expires_in": 600}),
    ],
)
def test_parallel_searches_log_in_once(clock, client, token):
    client.session = MagicMock()
    client.session.post.return_value = answer(token)
    client.session.request.return_value = answer({})
    client.session.get.return_value = answer({})
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(client.search, ["LM358"] * 5))
    client.session.post.assert_called_once()

    # A login that is not accepted any more is not used again
    client.session.request.return_value = answer({}, 401)
    client.session.get.return_value = answer({}, 401)
    with pytest.raises(ApiError):
        client.search("LM358")
    client.session.request.return_value = answer({})
    client.session.get.return_value = answer({})
    client.search("LM358")
    assert client.session.post.call_count == 2


def test_element14_is_asked_once_and_names_its_error(clock):
    client = Element14Client("key")
    client.session = MagicMock()
    client.session.request.return_value = answer({})
    assert client.search("LM358") == []
    client.session.request.assert_called_once()

    client.session.request.return_value = answer({}, 403)
    with pytest.raises(ApiError):
        client.search("LM358")
