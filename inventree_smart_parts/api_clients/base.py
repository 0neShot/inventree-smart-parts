"""
Base API Client
===============
Abstract base class for all distributor API clients.
Defines the standardized PartData structure and retry logic.
"""

import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import usage

logger = logging.getLogger("inventree_smart_parts.api")


def sanitize_error_message(msg: str) -> str:
    """Strip query parameters from URLs inside the error message to prevent credential/parameter leaks."""
    if not msg:
        return msg
    import re

    return re.sub(r"\?[^\s'\"]*", "", msg)


# ═══════════════════════════════════════════════════════════════════
#  Shared Data Structures
# ═══════════════════════════════════════════════════════════════════


@dataclass
class PriceBreak:
    """Represents a single price break from a supplier."""

    quantity: int
    price: float
    currency: str = "EUR"


@dataclass
class PartParameter:
    """Represents a single part parameter (e.g., 'Voltage Rating': '5V')."""

    name: str
    value: str
    unit: str = ""
    manual: bool = False


@dataclass
class PartData:
    """
    Normalized part data from a distributor API.

    This is the universal exchange format between API clients,
    the data merger, and the part creator.
    """

    # ── Identification ──
    mpn: str = ""
    manufacturer: str = ""
    description: str = ""
    name: str = ""

    # ── Classification ──
    category: str = ""  # Distributor's category string
    subcategory: str = ""  # Distributor's subcategory string

    # ── Supplier Info ──
    supplier_name: str = ""  # e.g., 'Mouser', 'DigiKey'
    supplier_sku: str = ""  # Supplier's part number / SKU
    supplier_url: str = ""  # Direct link to supplier page
    # Order numbers of the same part in other packagings, such as cut tape
    other_skus: List[str] = field(default_factory=list)

    # ── Technical Data ──
    datasheet_url: str = ""
    image_url: str = ""
    package: str = ""  # e.g., 'SOIC-8', 'TO-220'
    parameters: List[PartParameter] = field(default_factory=list)

    # ── Pricing & Stock ──
    price_breaks: List[PriceBreak] = field(default_factory=list)
    stock_available: Optional[int] = None
    minimum_order_qty: int = 1
    order_multiple: int = 1

    # ── Source Metadata ──
    source: str = ""  # API source identifier ('mouser', 'digikey', 'lcsc')
    raw_data: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0  # Match confidence (0.0 – 1.0)

    def is_exactly(self, term: str) -> bool:
        """True if the term is the MPN or an order number of this part."""
        numbers = (self.mpn, self.supplier_sku, *self.other_skus)
        return term.strip().lower() in [str(n).strip().lower() for n in numbers if n]

    def has_field(self, field_name: str) -> bool:
        """Check whether a field has a non-empty, non-default value."""
        val = getattr(self, field_name, None)
        if val is None:
            return False
        if isinstance(val, str):
            return bool(val.strip())
        if isinstance(val, list):
            return len(val) > 0
        return True


# ═══════════════════════════════════════════════════════════════════
#  Abstract Base Client
# ═══════════════════════════════════════════════════════════════════


# Seconds to wait if there were too many requests and the distributor does not say how
# long, and the longest time that a search waits
DEFAULT_PAUSE = 2
MAX_PAUSE = 10


def _describe_wait(seconds: Optional[int]) -> str:
    if not seconds:
        return ""
    if seconds < 90:
        return f", try again in {seconds} seconds"
    if seconds < 90 * 60:
        return f", try again in about {round(seconds / 60)} minutes"
    return f", try again in about {round(seconds / 3600)} hours"


class RateLimit:
    """Lets some requests through at once and then one every few seconds."""

    def __init__(self, seconds: float, burst: int = 1):
        self._seconds = seconds
        self._ahead = seconds * (burst - 1)
        self._turn = 0.0  # when the next request may start, without a burst
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            turn = max(self._turn, now - self._ahead)
            self._turn = turn + self._seconds
        if turn > now:
            time.sleep(turn - now)


class BaseApiClient(ABC):
    """
    Abstract base class for distributor API clients.

    Provides:
    - Automatic retry with exponential backoff
    - Configurable timeouts
    - Request rate-limiting
    - Standardized error handling

    A client can be used by several threads. They share its login, its connections
    and its rate limit.
    """

    # Subclasses must set these
    SOURCE_NAME: str = ""
    BASE_URL: str = ""
    # Seconds between two requests, and how many may come at once after a pause
    RATE_LIMIT: Tuple[float, int] = (0.5, 1)

    def __init__(self, timeout: int = 15, max_retries: int = 3):
        self.timeout = timeout
        self.session = requests.Session()
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET", "POST"],
            # It can be hours if a daily limit is reached, see _send
            respect_retry_after_header=False,
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry_strategy))
        self._rate_limit = RateLimit(*self.RATE_LIMIT)
        self._login_lock = threading.Lock()

    def _send(self, method: str, url: str, **options) -> requests.Response:
        """
        Send a request within the rate limit and count it.

        If the distributor says that it were too many, it is tried once more, but only
        if that is soon. Otherwise the search would hang until the next day.
        """
        for is_last in (False, True):
            self._rate_limit.wait()
            try:
                response = self.session.request(
                    method=method, url=url, timeout=self.timeout, **options
                )
            except requests.exceptions.RequestException:
                usage.count(self.SOURCE_NAME)
                raise
            limit = usage.count(self.SOURCE_NAME, response)
            if not limit:
                return response
            seconds = DEFAULT_PAUSE if limit.seconds is None else limit.seconds
            if is_last or limit.is_daily or seconds > MAX_PAUSE:
                break
            time.sleep(seconds)

        reason = "the daily limit is reached" if limit.is_daily else "too many requests"
        raise ApiLimitError(
            f"{self.SOURCE_NAME}: {reason}{_describe_wait(limit.seconds)}"
        )

    def _request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict] = None,
        json_data: Optional[Dict] = None,
        params: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        Make an HTTP request with rate limiting and error handling.

        Returns parsed JSON response or raises an exception.
        """
        try:
            response = self._send(
                method, url, headers=headers or {}, json=json_data, params=params
            )
            response.raise_for_status()

            try:
                data = response.json()
            except (ValueError, TypeError):
                logger.error(
                    f"[{self.SOURCE_NAME}] Non-JSON response from {url} "
                    f"(status={response.status_code}, "
                    f"content-type={response.headers.get('content-type', '?')})"
                )
                raise ApiError(f"{self.SOURCE_NAME} API returned non-JSON response")

            if not isinstance(data, dict):
                logger.error(
                    f"[{self.SOURCE_NAME}] Expected dict, got {type(data).__name__} "
                    f"from {url}"
                )
                raise ApiError(
                    f"{self.SOURCE_NAME} API returned unexpected data format"
                )

            return data

        except requests.exceptions.Timeout:
            cleaned_url = url.split("?")[0]
            logger.error(f"[{self.SOURCE_NAME}] Request timeout for URL: {cleaned_url}")
            raise ApiTimeoutError(f"{self.SOURCE_NAME} API request timed out")

        except requests.exceptions.HTTPError as e:
            status = e.response.status_code if e.response is not None else "unknown"
            raw_err_msg = str(e)
            cleaned_msg = sanitize_error_message(raw_err_msg)
            logger.error(f"[{self.SOURCE_NAME}] HTTP {status} error: {cleaned_msg}")
            raise ApiHttpError(
                f"{self.SOURCE_NAME} API returned HTTP {status}: {cleaned_msg}",
                status_code=status,
                response=e.response,
            )

        except requests.exceptions.ConnectionError:
            cleaned_url = url.split("?")[0]
            logger.error(
                f"[{self.SOURCE_NAME}] Connection failed for URL: {cleaned_url}"
            )
            raise ApiConnectionError(f"Could not connect to {self.SOURCE_NAME} API")

        except requests.exceptions.RequestException as e:
            raw_err_msg = str(e)
            cleaned_msg = sanitize_error_message(raw_err_msg)
            logger.error(f"[{self.SOURCE_NAME}] Request error: {cleaned_msg}")
            raise ApiError(f"{self.SOURCE_NAME} API error: {cleaned_msg}")

    @abstractmethod
    def search_by_mpn(self, mpn: str) -> Optional[PartData]:
        """
        Search for a part by Manufacturer Part Number.

        Returns a PartData instance if found, or None if no match.
        """
        ...

    @abstractmethod
    def search(self, term: str) -> List[PartData]:
        """
        Search for parts and return all hits, in the order of the distributor.

        Unlike search_by_mpn, the hits may be other parts than the searched one.
        """
        ...

    @abstractmethod
    def test_connection(self) -> Dict[str, Any]:
        """
        Test the API connection and credentials.

        Returns a dict with keys:
        - 'success': bool
        - 'message': str
        - 'details': optional dict with extra info
        """
        ...


# ═══════════════════════════════════════════════════════════════════
#  Custom Exceptions
# ═══════════════════════════════════════════════════════════════════


class ApiError(Exception):
    """Base exception for API client errors."""

    pass


class ApiTimeoutError(ApiError):
    """API request timed out."""

    pass


class ApiConnectionError(ApiError):
    """Could not connect to the API."""

    pass


class ApiHttpError(ApiError):
    """API returned an HTTP error status."""

    def __init__(self, message: str, status_code=None, response=None):
        super().__init__(message)
        self.status_code = status_code
        self.response = response


class ApiLimitError(ApiError):
    """The distributor does not accept more requests at the moment."""


class ApiAuthError(ApiError):
    """API authentication failed."""

    pass
