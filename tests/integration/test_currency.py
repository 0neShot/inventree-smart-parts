"""DigiKey is asked for prices in InvenTree's default currency."""

from unittest.mock import patch

from common.models import InvenTreeSetting
from plugin import registry

from .base import SmartPartsTestCase


class CurrencyTest(SmartPartsTestCase):
    def test_digikey_uses_the_default_currency(self):
        from inventree_smart_parts.batch.importer import _process_single_row
        from inventree_smart_parts.services.part_search import search_sources

        InvenTreeSetting.set_setting("INVENTREE_DEFAULT_CURRENCY", "GBP", None)
        plugin = registry.get_plugin("smartparts")
        for source in ("MOUSER", "LCSC", "ELEMENT14", "TME"):
            plugin.set_setting(f"{source}_ENABLED", False)
        plugin.set_setting("DIGIKEY_ENABLED", True)

        searches = {
            "dashboard": lambda: search_sources(plugin, "LM358"),
            "batch": lambda: _process_single_row({"mpn": "LM358"}, 1, plugin),
        }
        for name, search in searches.items():
            with (
                self.subTest(name),
                patch("inventree_smart_parts.api_clients.DigiKeyClient") as client,
            ):
                client.return_value.search_by_mpn.return_value = None
                search()
                self.assertEqual(client.call_args.kwargs["currency"], "GBP")
