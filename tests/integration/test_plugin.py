"""Checks that the plugin loads and serves its pages."""

from plugin import registry

from .base import SmartPartsTestCase


class PluginLoadTest(SmartPartsTestCase):
    """Basic checks that must hold on every supported InvenTree version."""

    def test_plugin_is_active(self):
        plugin = registry.get_plugin("smartparts")

        self.assertIsNotNone(plugin)
        self.assertTrue(plugin.is_active())

    def test_pages_open(self):
        pages = ["", "batch/", "parameters/", "settings/", "logs/", "purescan/"]

        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(f"/plugin/smartparts/{page}")
                self.assertEqual(response.status_code, 200)
