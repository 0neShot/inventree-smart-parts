"""Checks that the plugin loads and serves its pages."""

from pathlib import Path
from unittest.mock import Mock

from company.models import Company
from part.models import Part
from plugin import registry

import inventree_smart_parts

from .base import SmartPartsTestCase


class PluginLoadTest(SmartPartsTestCase):
    """Basic checks that must hold on every supported InvenTree version."""

    def test_plugin_is_active(self):
        plugin = registry.get_plugin("smartparts")

        self.assertIsNotNone(plugin)
        self.assertTrue(plugin.is_active())

    def test_pages_open(self):
        pages = ["", "parameters/", "settings/", "logs/", "purescan/"]

        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(f"/plugin/smartparts/{page}")
                self.assertEqual(response.status_code, 200)

    def test_parts_are_created_in_inventree_itself(self):
        """The search, the editor and the batch page are gone (#95)."""
        for page in ("search/", "create/", "batch/", "batch/upload/", "api/search/"):
            with self.subTest(page=page):
                response = self.client.get(f"/plugin/smartparts/{page}")
                # InvenTree 1.6 sends unknown addresses to its start page
                self.assertIn(response.status_code, (302, 404))
                self.assertNotIn("smartparts", response.get("Location", ""))

        plugin = registry.get_plugin("smartparts")
        request = Mock(user=self.user)
        for model in ("part", "partcategory"):
            context = {"target_model": model, "target_id": 1}
            self.assertEqual(plugin.get_ui_panels(request, context), [])

    def test_files_of_panels_and_widgets_exist(self):
        plugin = registry.get_plugin("smartparts")
        self.user.is_superuser = True
        self.user.save()
        board = Part.objects.create(name="Board", description="Made up", assembly=True)
        maker = Company.objects.create(name="TI", is_manufacturer=True)
        request = Mock(user=self.user)
        items = plugin.get_ui_dashboard_items(request, {})
        for model, pk in (("part", board.pk), ("company", maker.pk)):
            context = {"target_model": model, "target_id": pk}
            items += plugin.get_ui_panels(request, context)

        self.assertEqual(len(items), 4)
        folder = Path(inventree_smart_parts.__file__).parent / "static"
        for item in items:
            path, function = item["source"].split(":")
            file = folder / path.removeprefix("/static/plugins/smartparts/")
            self.assertIn(f"function {function}(", file.read_text(), path)
