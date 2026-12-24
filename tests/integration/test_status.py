"""The page of SmartParts in InvenTree, for everyone and for administrators."""

from unittest.mock import patch

from common.models import InvenTreeSetting
from part.models import PartCategory
from plugin import registry

from .base import SmartPartsTestCase

STATUS = "/plugin/smartparts/api/v1/status/"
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

    def page(self, place="admincenter"):
        """Return the page as InvenTree gets it for this place, or None."""
        pages = self.client.get(
            "/api/plugins/ui/features/panel/", {"target_model": place}
        ).json()
        found = [page for page in pages if page["plugin_name"] == "smartparts"]
        return found[0] if found else None

    def problems(self):
        checks = self.page()["context"]["checks"]
        self.assertEqual(self.client.get(STATUS).json()["checks"], checks)
        return [check["name"] for check in checks if not check["ok"]]

    def be_a_normal_user(self):
        self.user.is_staff = self.user.is_superuser = False
        self.user.save()

    def test_everything_works(self):
        self.assertEqual(self.problems(), [])

    def test_each_problem_is_named(self):
        self.switches["ENABLE_PLUGINS_EVENTS"] = False
        self.assertEqual(self.problems(), ["Event integration"])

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

    def test_distributors(self):
        self.be_a_normal_user()
        self.plugin.set_setting("LCSC_ENABLED", True)
        self.plugin.set_setting("MOUSER_ENABLED", True)
        self.plugin.set_setting("MOUSER_API_KEY", "")
        self.plugin.set_setting("TME_ENABLED", False)

        answer = self.client.get(STATUS).json()["distributors"]
        found = {entry["source"]: entry for entry in answer}
        self.assertEqual(len(found), 5)
        self.assertEqual(found["lcsc"]["state"], "ready")
        self.assertIn("requests", found["lcsc"]["left"]["text"])
        self.assertEqual(
            (found["mouser"]["state"], found["mouser"]["left"]), ("no_key", None)
        )
        self.assertEqual(found["tme"]["state"], "off")

        self.client.logout()
        self.assertIn(self.client.get(STATUS).status_code, (302, 401, 403))

    def test_each_user_has_one_page(self):
        self.assertEqual(self.page()["key"], "smartparts-admin")
        self.assertIsNone(self.page("core"))
        self.assertIn("settings_url", self.page()["context"])

        self.be_a_normal_user()
        self.assertIsNone(self.page())
        self.assertEqual(self.page("core")["key"], "smartparts-status")
        self.assertNotIn("settings_url", self.page("core")["context"])

    def test_old_addresses_lead_to_the_page(self):
        for expected in (
            "/web/settings/admin/smartparts-admin/",
            "/web/core/index/smartparts-status/",
        ):
            for old in ("", "settings/", "logs/", "parameters/"):
                with self.subTest(old, expected=expected):
                    self.assertRedirects(
                        self.client.get(f"/plugin/smartparts/{old}"),
                        expected,
                        fetch_redirect_response=False,
                    )
            self.be_a_normal_user()
