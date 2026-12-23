"""The label that is printed when stock is received."""

import json
from unittest.mock import patch

from django.apps import apps
from django.core.cache import cache

from common.models import DataOutput, InvenTreeUserSetting
from machine.models import MachineConfig
from machine.registry import registry as machines
from plugin import registry
from plugin.models import PluginSetting
from report.models import LabelTemplate
from stock.models import StockLocation

from .test_create import URL, CreateTestCase

DRIVER = "test-label-printer-options"  # part of InvenTree, for tests


class LabelPrintTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        apps.get_app_config("report").create_default_labels()
        self.template = LabelTemplate.objects.get(model_type="stockitem")
        self.shelf = StockLocation.objects.create(name="Shelf")
        self.plugin.set_setting("DEFAULT_STOCK_LABEL", 0)
        self.plugin.set_setting("DEFAULT_PRINT_PLUGIN", "")

    def receive(self, **body):
        """Create a part with stock and return the result of the label print."""
        body = {
            "stock_quantity": 20,
            "stock_location_id": self.shelf.pk,
            "print_label": True,
            "label_template_id": self.template.pk,
            **body,
        }
        return self.create(**body)["label"]

    def add_printer(self, name):
        registry.set_plugin_state("label-printer-test-plugin", True)
        machines.initialize(main=True)
        printer = MachineConfig.objects.create(
            name=name, machine_type="label-printer", driver=DRIVER, active=True
        )
        self.addCleanup(printer.delete)
        return printer

    def printed(self, **body):
        """Return the printer and the options that the driver was called with."""
        driver = machines.get_driver_instance(DRIVER)
        with patch.object(driver, "print_label") as print_label:
            answer = self.receive(**body)
        self.assertTrue(answer["success"], answer)
        call = print_label.call_args
        return call.args[0].name, call.kwargs["printing_options"], answer["message"]

    def test_first_template_without_a_setting(self):
        url = f"{URL}api/label/templates/"
        self.assertEqual(self.client.get(url).json()["default_id"], self.template.pk)

        self.assertTrue(self.receive(label_template_id=None)["success"])
        output = DataOutput.objects.get()
        self.assertEqual(output.template_name, self.template.name)
        self.assertEqual(output.user, self.user)

    def test_template_from_the_settings(self):
        other = LabelTemplate.objects.create(
            name="ZZ small", model_type="stockitem", template=self.template.template
        )
        self.plugin.set_setting("DEFAULT_STOCK_LABEL", other.pk)

        self.assertTrue(self.receive(label_template_id=None)["success"])
        self.assertEqual(DataOutput.objects.get().template_name, "ZZ small")

    def test_template_is_chosen_from_a_list(self):
        self.user.is_staff = True
        self.user.save()
        url = "/api/plugins/smartparts/settings/DEFAULT_STOCK_LABEL/"
        setting = self.client.get(url).json()
        self.assertEqual(setting["type"], "related field")
        self.assertEqual(setting["model_name"], "report.labeltemplate")
        self.assertEqual(setting["model_filters"]["model_type"], "stockitem")

        # None clears the list, 0 was the default before
        for value, status in ((self.template.pk, 200), (None, 400), (0, 400)):
            answer = self.client.patch(
                url, json.dumps({"value": value}), content_type="application/json"
            )
            self.assertEqual(answer.status_code, 200, answer.content)
            self.assertTrue(self.receive(mpn=f"X{value}", label_template_id=None))
            answer = self.post("api/purescan/print/", {"stock_item_id": 1_000_000})
            message = answer.json().get("error", "")
            self.assertEqual("template" in message, status == 400, message)

    def test_missing_template_is_reported(self):
        LabelTemplate.objects.all().delete()
        answer = self.receive(label_template_id=None)
        self.assertFalse(answer["success"])
        self.assertIn("template", answer["message"])

    def test_no_label_if_not_wanted(self):
        self.assertIsNone(self.receive(print_label=False))
        self.assertFalse(DataOutput.objects.exists())

    def test_pdf_can_be_opened(self):
        answer = self.receive()
        self.assertEqual(answer["url"], DataOutput.objects.get().output.url)

    def test_printer_comes_before_pdf(self):
        self.add_printer("Dymo")
        name, options, message = self.printed()

        self.assertEqual(name, "Dymo")
        self.assertIn("Dymo", message)
        self.assertEqual(options, {"copies": 1, "label": "12"})  # driver defaults

    def test_last_used_printer(self):
        printers = [self.add_printer("Dymo"), self.add_printer("Zebra")]
        for printer in printers:
            InvenTreeUserSetting.set_setting(
                "LAST_USED_PRINTING_MACHINES", str(printer.pk), user=self.user
            )
            self.assertEqual(self.printed(mpn=f"{printer.name}1")[0], printer.name)

    def test_print_plugin_is_chosen_from_a_list(self):
        self.user.is_staff = True
        self.user.save()
        url = "/api/plugins/smartparts/settings/DEFAULT_PRINT_PLUGIN/"
        choices = {c["value"] for c in self.client.get(url).json()["choices"]}
        self.assertLessEqual({"", "inventreelabel", "inventreelabelmachine"}, choices)

        # A slug that was typed in before is kept, for example of a printer driver
        PluginSetting.objects.filter(key="DEFAULT_PRINT_PLUGIN").update(
            value="label-printer-test-plugin"
        )
        cache.clear()
        answer = self.client.get(url).json()
        self.assertEqual(answer["value"], "label-printer-test-plugin")
        self.add_printer("Dymo")
        self.assertEqual(self.printed()[0], "Dymo")

        for value, status in (("inventreelabel", 200), ("", 200), ("typo", 400)):
            answer = self.client.patch(
                url, json.dumps({"value": value}), content_type="application/json"
            )
            self.assertEqual(answer.status_code, status, answer.content)

    def test_missing_printer_is_reported(self):
        self.plugin.set_setting("DEFAULT_PRINT_PLUGIN", "inventreelabelmachine")
        answer = self.receive()
        self.assertFalse(answer["success"])
        self.assertIn("printer", answer["message"])
