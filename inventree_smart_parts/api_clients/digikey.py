"""
DigiKey API Client
==================
Integration with DigiKey Product Information API v4.
Uses OAuth2 Client Credentials flow for server-to-server authentication.
"""

import time
import logging
from typing import Optional, Dict, Any, List, Tuple
from urllib.parse import urljoin

from .base import (
    BaseApiClient,
    PartData,
    PriceBreak,
    PartParameter,
    ApiError,
    ApiAuthError,
    ApiHttpError,
)

logger = logging.getLogger("inventree_smart_parts.api.digikey")


# DigiKey answers in USD unless the site and the currency match. For the euro, any
# country of the euro area gives the same currency.
SITES = {
    "USD": "US",
    "EUR": "DE",
    "GBP": "UK",  # not GB
    "AUD": "AU",
    "CAD": "CA",
    "CHF": "CH",
    "CNY": "CN",
    "CZK": "CZ",
    "DKK": "DK",
    "HKD": "HK",
    "HUF": "HU",
    "ILS": "IL",
    "INR": "IN",
    "JPY": "JP",
    "KRW": "KR",
    "MXN": "MX",
    "NOK": "NO",
    "NZD": "NZ",
    "PLN": "PL",
    "RON": "RO",
    "SEK": "SE",
    "SGD": "SG",
    "TWD": "TW",
    "ZAR": "ZA",
}


def _full_url(url: Optional[str]) -> str:
    """DigiKey also gives addresses without "https:" or without the host."""
    return urljoin("https://www.digikey.com", url) if url else ""


class DigiKeyClient(BaseApiClient):
    """Client for the DigiKey Product Information API v4."""

    SOURCE_NAME = "digikey"
    BASE_URL = "https://api.digikey.com"
    TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
    SEARCH_URL = "https://api.digikey.com/products/v4/search/keyword"

    def __init__(
        self, client_id: str, client_secret: str, currency: str = "USD", **kwargs
    ):
        super().__init__(**kwargs)
        self.currency = currency if currency in SITES else "USD"
        self.client_id = client_id
        self.client_secret = client_secret
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0

    def _authenticate(self):
        with self._login_lock:
            self._log_in()

    def _log_in(self):
        """
        Obtain an OAuth2 access token using Client Credentials grant.
        Tokens are cached until expiry.
        """
        if self._access_token and time.time() < self._token_expiry:
            return  # Token still valid

        if not self.client_id or not self.client_secret:
            raise ApiAuthError("DigiKey Client ID and/or Client Secret not configured")

        logger.info("[DigiKey] Requesting OAuth2 access token...")

        try:
            response = self.session.post(
                self.TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=self.timeout,
            )
            response.raise_for_status()

            token_data = response.json()
            self._access_token = token_data["access_token"]
            # Expire 60 seconds early to be safe
            expires_in = token_data.get("expires_in", 3600)
            self._token_expiry = time.time() + expires_in - 60

            logger.info("[DigiKey] OAuth2 token obtained successfully")

        except Exception as e:
            self._access_token = None
            self._token_expiry = 0
            raise ApiAuthError(f"DigiKey authentication failed: {e}")

    def _get_auth_headers(self) -> Dict[str, str]:
        """Return headers with a valid OAuth2 bearer token."""
        self._authenticate()
        return {
            "Authorization": f"Bearer {self._access_token}",
            "X-DIGIKEY-Client-Id": self.client_id,
            "X-DIGIKEY-Locale-Site": SITES[self.currency],
            "X-DIGIKEY-Locale-Language": "en",
            "X-DIGIKEY-Locale-Currency": self.currency,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def search_by_mpn(self, mpn: str) -> Optional[PartData]:
        """Search DigiKey for a part by MPN."""
        products, currency = self._find_products(mpn)
        best = self._find_best_match(products, mpn)
        if best is None:
            logger.info(f"[DigiKey] No results found for MPN: {mpn}")
            return None

        return self._parse_part(best, mpn, currency)

    def search(self, term: str) -> List[PartData]:
        products, currency = self._find_products(term)
        parts = [self._parse_part(raw, term, currency) for raw in products]
        # An exact match is also among the other products
        return list({part.supplier_sku: part for part in parts}.values())

    def _find_products(self, term: str) -> Tuple[List[Dict], str]:
        """Return the products and the currency of their prices."""
        if not self.client_id or not self.client_secret:
            raise ApiError("DigiKey credentials are not configured")

        headers = self._get_auth_headers()

        payload = {
            "Keywords": term,
            "RecordCount": 10,
            "RecordStartPosition": 0,
            "ExcludeMarketPlaceProducts": True,
        }

        logger.info(f"[DigiKey] Searching for: {term}")
        try:
            data = self._request(
                "POST", self.SEARCH_URL, headers=headers, json_data=payload
            )
        except ApiHttpError as e:
            if e.status_code == 401:
                self._access_token = None  # the next search logs in again
            raise

        products = (data.get("ExactMatches") or []) + (data.get("Products") or [])
        used = (data.get("SearchLocaleUsed") or {}).get("Currency") or self.currency
        return products, used

    def _find_best_match(self, products: List[Dict], mpn: str) -> Optional[Dict]:
        """Find product with closest MPN match."""
        wanted = mpn.lower().strip()

        for product in products:
            numbers = [product.get("ManufacturerProductNumber")] + [
                variation.get("DigiKeyProductNumber")
                for variation in product.get("ProductVariations") or []
            ]
            if wanted in [(number or "").lower().strip() for number in numbers]:
                return product

        for product in products:
            if wanted in (product.get("ManufacturerProductNumber") or "").lower():
                return product

        return None

    def _parse_part(
        self, raw: Dict[str, Any], search_mpn: str, currency: str
    ) -> PartData:
        """Convert DigiKey product data to PartData."""
        # A product has one variation per packaging, such as reel or cut tape. Order
        # number, prices and minimum quantity have to come from the same one.
        variations = raw.get("ProductVariations") or [{}]
        variation = next((v for v in variations if v.get("StandardPricing")), None)
        variation = variation or variations[0]

        price_breaks = [
            PriceBreak(
                quantity=int(price["BreakQuantity"]),
                price=float(price["UnitPrice"]),
                currency=currency,
            )
            for price in variation.get("StandardPricing") or []
            if price.get("BreakQuantity") and price.get("UnitPrice")
        ]
        if not price_breaks and raw.get("UnitPrice"):
            price_breaks.append(
                PriceBreak(quantity=1, price=float(raw["UnitPrice"]), currency=currency)
            )

        parameters = [
            PartParameter(name=param["ParameterText"], value=param["ValueText"])
            for param in raw.get("Parameters") or []
            if param.get("ParameterText")
            and param.get("ValueText") not in (None, "", "-")
        ]
        values = {param.name: param.value for param in parameters}

        # The category contains its subcategory, and so on
        categories = []
        category = raw.get("Category")
        while category:
            categories.append(category.get("Name") or "")
            category = next(iter(category.get("ChildCategories") or []), None)

        mpn = raw.get("ManufacturerProductNumber") or search_mpn
        manufacturer = (raw.get("Manufacturer") or {}).get("Name") or ""
        description = raw.get("Description") or {}

        return PartData(
            mpn=mpn,
            manufacturer=manufacturer,
            description=description.get("DetailedDescription")
            or description.get("ProductDescription")
            or "",
            name=f"{manufacturer} {mpn}" if manufacturer else mpn,
            category=" > ".join(filter(None, categories)),
            supplier_name="DigiKey",
            supplier_sku=variation.get("DigiKeyProductNumber") or mpn,
            other_skus=[
                v["DigiKeyProductNumber"]
                for v in variations
                if v is not variation and v.get("DigiKeyProductNumber")
            ],
            supplier_url=_full_url(raw.get("ProductUrl")),
            datasheet_url=_full_url(raw.get("DatasheetUrl")),
            image_url=_full_url(raw.get("PhotoUrl")),
            package=values.get("Supplier Device Package")
            or values.get("Package / Case")
            or "",
            parameters=parameters,
            price_breaks=price_breaks,
            stock_available=raw.get("QuantityAvailable"),
            minimum_order_qty=variation.get("MinimumOrderQuantity") or 1,
            source="digikey",
            raw_data=raw,
            confidence=1.0 if mpn.lower() == search_mpn.lower().strip() else 0.8,
        )

    def test_connection(self) -> Dict[str, Any]:
        """Test DigiKey API connectivity by authenticating."""
        try:
            if not self.client_id or not self.client_secret:
                return {
                    "success": False,
                    "message": "Client ID and/or Client Secret not configured",
                }

            self._authenticate()
            return {
                "success": True,
                "message": "Connected successfully. OAuth2 authentication OK.",
                "details": {
                    "token_expires_in": int(self._token_expiry - time.time()),
                },
            }

        except ApiAuthError as e:
            from .base import sanitize_error_message

            return {
                "success": False,
                "message": f"Authentication failed: {sanitize_error_message(str(e))}",
            }
        except Exception as e:
            from .base import sanitize_error_message

            return {
                "success": False,
                "message": f"Unexpected error: {sanitize_error_message(str(e))}",
            }
