"""Shared base class for tests that need a real InvenTree instance."""

from InvenTree.unit_test import InvenTreeTestCase
from plugin import registry


class SmartPartsTestCase(InvenTreeTestCase):
    """Test case with SmartParts loaded and active.

    The registry starts before the test database exists, so the plugins have to
    be loaded again here.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        registry.reload_plugins(full_reload=True, collect=True)
        registry.set_plugin_state("smartparts", True)
