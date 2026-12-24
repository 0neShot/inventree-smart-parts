# Adding a Distributor

The clients in `api_clients/` turn the answer of a distributor into `PartData`. Everything after that is the same for all. `lcsc.py` is a short example.

## 1. Write the client

Create `api_clients/arrow.py`, for example:

```python
from typing import Any, Dict, List, Optional

from .base import ApiAuthError, BaseApiClient, PartData, PartParameter, PriceBreak


class ArrowClient(BaseApiClient):
    SOURCE_NAME = "arrow"
    BASE_URL = "https://api.example.com"
    # Seconds between two requests, and how many may come at once after a pause
    RATE_LIMIT = (0.5, 1)

    def __init__(self, api_key: str = "", **kwargs):
        super().__init__(**kwargs)
        self.api_key = api_key

    def search_by_mpn(self, mpn: str) -> Optional[PartData]:
        """Return the part with exactly this MPN or order number, or None."""
        return next((hit for hit in self.search(mpn) if hit.is_exactly(mpn)), None)

    def search(self, term: str) -> List[PartData]:
        """Return all hits, which can be other parts than the searched one."""
        if not self.api_key:
            raise ApiAuthError("Arrow API key not configured")
        answer = self._request(
            "GET",
            f"{self.BASE_URL}/search",
            headers={"Authorization": f"Bearer {self.api_key}"},
            params={"q": term},
        )
        return [self._read(item) for item in answer.get("items", [])]

    def test_connection(self) -> Dict[str, Any]:
        try:
            self.search("LM358")
        except Exception as e:
            return {"success": False, "message": str(e)}
        return {"success": True, "message": "Connected successfully"}

    def _read(self, item: Dict) -> PartData:
        return PartData(
            source=self.SOURCE_NAME,
            supplier_name="Arrow",
            mpn=item["mpn"],
            manufacturer=item["manufacturer"],
            supplier_sku=item["sku"],
            supplier_url=item["url"],
            category=item["category"],
            description=item["description"],
            parameters=[PartParameter(p["name"], p["value"]) for p in item["specs"]],
            price_breaks=[
                PriceBreak(p["quantity"], p["price"], p["currency"])
                for p in item["prices"]
            ],
        )
```

Use `_request()` for every call. It keeps to the rate limit, tries again after a failure, and removes keys from error messages.

Leave a value empty if the distributor does not have it. Never invent an order number.

## 2. Make it known

| File | What to add |
| :--- | :--- |
| `api_clients/__init__.py` | The class |
| `core.py` | The settings `ARROW_ENABLED` and `ARROW_API_KEY`, this one with `"protected": True`, and the name in the default of `API_PRIORITY` |
| `services/part_search.py` | The name in `SOURCES`, the settings in `_KEYS`, and the client in `_client_options()` |
| `supplier_import.py` | The name for the import dialog in `NAMES` |
| `views.py`, `templates/`, `static/` | The state and the **Test** button on the SmartParts pages. Search for `tme` to find the places |

If its labels are not read yet, see "A new label format" in [CONTRIBUTING.md](https://github.com/0neShot/inventree-smart-parts/blob/main/CONTRIBUTING.md).

## 3. Test it

Save an answer of the distributor, remove keys and customer data, and write a test that reads it. Tests must not call the distributor. Also add its categories to `tests/categories.json`.
