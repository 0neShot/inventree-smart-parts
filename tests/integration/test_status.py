"""The status for everyone and the page in the Admin Center."""

from importlib.resources import files
from unittest.mock import patch

from common.models import InvenTreeSetting
from part.models import PartCategory
from plugin import registry

from .base import SmartPartsTestCase

PAGE = "/plugin/smartparts/settings/"
WORKER = "InvenTree.status.is_worker_running"


class StatusTest(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        self.plugin = registry.get_plugin("smartparts")
        PartCategory.objects.create(name="Uncategorized")
        # The settings of the test environment are fixed, so they are replaced
        self.switches = {
            "ENABLE_PLUGINS_URL": True,
            "ENABLE_PLUGINS_INTERFACE": True,
            "ENABLE_PLUGINS_EVENTS": True,
        }
        original = InvenTreeSetting.get_setting
        self.start(
            patch.object(
                InvenTreeSetting,
                "get_setting",
                lambda key, *args, **kwargs: (
                    self.switches[key]
                    if key in self.switches
                    else original(key, *args, **kwargs)
                ),
            )
        )
        self.worker = self.start(patch(WORKER, return_value=True))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def admin_page(self):
        """Return the page in the Admin Center as InvenTree gets it, or None."""
        pages = self.client.get(
            "/api/plugins/ui/features/panel/", {"target_model": "admincenter"}
        ).json()
        found = [page for page in pages if page["plugin_name"] == "smartparts"]
        return found[0] if found else None

    def problems(self):
        checks = self.admin_page()["context"]["checks"]
        return [check["name"] for check in checks if not check["ok"]]

    def test_everything_works(self):
        self.assertEqual(self.problems(), [])
        self.assertNotContains(self.client.get(PAGE), 'sp-problem"')

    def test_each_problem_is_named(self):
        self.switches["ENABLE_PLUGINS_EVENTS"] = False
        self.assertEqual(self.problems(), ["Event integration"])
        self.assertContains(self.client.get(PAGE), "does not learn from parts")

        self.worker.return_value = False
        PartCategory.objects.all().delete()
        self.plugin.set_setting("LCSC_ENABLED", False)
        self.assertEqual(
            self.problems(),
            [
                "Event integration",
                "Background worker",
                "Distributors",
                "Default category",
            ],
        )

    def test_the_page_is_for_everyone_but_settings_are_not(self):
        self.user.is_staff = self.user.is_superuser = False
        self.user.save()
        answer = self.client.get(PAGE)
        self.assertContains(answer, "Scanner Diagnostic Tool")
        self.assertContains(answer, "testApi('mouser', this)")
        self.assertNotContains(answer, "Learned Lists")

        self.user.is_staff = True
        self.user.save()
        self.assertContains(self.client.get(PAGE), "Learned Lists")

    def test_admin_center(self):
        self.user.is_staff = self.user.is_superuser = False
        self.user.save()
        self.assertIsNone(self.admin_page())

        self.user.is_staff = True
        self.user.save()
        source = self.admin_page()["source"].split(":")[0]
        path = source.split("/plugins/smartparts/")[1]
        self.assertTrue((files("inventree_smart_parts") / "static" / path).is_file())

    def test_old_address_of_the_parameters(self):
        answer = self.client.get("/plugin/smartparts/parameters/")
        self.assertRedirects(
            answer,
            "/web/settings/admin/smartparts-admin/",
            fetch_redirect_response=False,
        )
