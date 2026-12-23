"""The distributors SmartParts can ask, and their clients with the plugin settings."""

from common.currency import currency_code_default

from .. import api_clients

# Source name: (name for the user, settings without which no search is possible)
DISTRIBUTORS = {
    "mouser": ("Mouser", ("MOUSER_API_KEY",)),
    "digikey": ("DigiKey", ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET")),
    "lcsc": ("LCSC", ()),
    "element14": ("Farnell / element14", ("ELEMENT14_API_KEY",)),
    "tme": ("TME", ("TME_API_TOKEN", "TME_API_SECRET")),
}


def is_enabled(plugin, source: str) -> bool:
    return bool(plugin.get_setting(f"{source.upper()}_ENABLED"))


def is_ready(plugin, source: str) -> bool:
    """True if the distributor is enabled and its keys are entered."""
    _, keys = DISTRIBUTORS[source]
    return is_enabled(plugin, source) and all(plugin.get_setting(key) for key in keys)


def create_client(plugin, source: str) -> api_clients.BaseApiClient:
    setting = plugin.get_setting
    if source == "mouser":
        return api_clients.MouserClient(api_key=setting("MOUSER_API_KEY"))
    if source == "digikey":
        return api_clients.DigiKeyClient(
            client_id=setting("DIGIKEY_CLIENT_ID"),
            client_secret=setting("DIGIKEY_CLIENT_SECRET"),
            currency=currency_code_default(),
        )
    if source == "lcsc":
        return api_clients.LCSCClient()
    if source == "element14":
        return api_clients.Element14Client(
            api_key=setting("ELEMENT14_API_KEY"),
            store_name=setting("ELEMENT14_STORE") or "uk.farnell.com",
        )
    if source == "tme":
        return api_clients.TMEClient(
            token=setting("TME_API_TOKEN"),
            secret=setting("TME_API_SECRET"),
            country=setting("TME_COUNTRY") or "DE",
            currency=setting("TME_CURRENCY") or "EUR",
        )
    raise ValueError(f"Unknown provider: {source}")
