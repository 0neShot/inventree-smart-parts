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
from stock.models import StockItem, StockLocation

from .test_create import CreateTestCase
from .test_import import add_part

DRIVER = "test-label-printer-options"  # part of InvenTree, for tests


class LabelPrintTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        apps.get_app_config("report").create_default_labels()
        self.template = LabelTemplate.objects.get(model_type="stockitem")
        self.shelf = StockLocation.objects.create(name="Shelf")
        self.part = add_part("LM358")
        self.plugin.set_setting("DEFAULT_STOCK_LABEL", 0)
        self.plugin.set_setting("DEFAULT_PRINT_PLUGIN", "")

    def print(self):
        """Print the label of new stock like the scan menu, and return the answer."""
        stock = StockItem.objects.create(
            part=self.part, location=self.shelf, quantity=20
        )
        return self.post("api/v1/scan/print/", {"stock": stock.pk})

    def add_printer(self, name):
        registry.set_plugin_state("label-printer-test-plugin", True)
        machines.initialize(main=True)
        printer = MachineConfig.objects.create(
            name=name, machine_type="label-printer", driver=DRIVER, active=True
        )
        self.addCleanup(printer.delete)
        return printer

    def printed(self):
        """Return the printer and the options that the driver was called with."""
        driver = machines.get_driver_instance(DRIVER)
        with patch.object(driver, "print_label") as print_label:
            answer = self.print()
        self.assertEqual(answer.status_code, 200, answer.content)
        call = print_label.call_args
        return call.args[0].name, call.kwargs["printing_options"]

    def test_first_template_without_a_setting(self):
        self.assertEqual(self.print().status_code, 200)
        output = DataOutput.objects.get()
        self.assertEqual(output.template_name, self.template.name)
        self.assertEqual(output.user, self.user)

    def test_template_from_the_settings(self):
        other = LabelTemplate.objects.create(
            name="ZZ small", model_type="stockitem", template=self.template.template
        )
        self.plugin.set_setting("DEFAULT_STOCK_LABEL", other.pk)

        self.assertEqual(self.print().status_code, 200)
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
            self.assertEqual(self.print().status_code, 200)
            answer = self.post("api/purescan/print/", {"stock_item_id": 1_000_000})
            message = answer.json().get("error", "")
            self.assertEqual("template" in message, status == 400, message)

    def test_missing_template_is_reported(self):
        LabelTemplate.objects.all().delete()
        answer = self.print()
        self.assertEqual(answer.status_code, 400)
        self.assertIn("template", str(answer.json()))

    def test_pdf_can_be_opened(self):
        answer = self.print().json()
        self.assertEqual(answer["url"], DataOutput.objects.get().output.url)

    def test_printer_comes_before_pdf(self):
        self.add_printer("Dymo")
        name, options = self.printed()

        self.assertEqual(name, "Dymo")
        self.assertEqual(options, {"copies": 1, "label": "12"})  # driver defaults

    def test_last_used_printer(self):
        printers = [self.add_printer("Dymo"), self.add_printer("Zebra")]
        for printer in printers:
            InvenTreeUserSetting.set_setting(
                "LAST_USED_PRINTING_MACHINES", str(printer.pk), user=self.user
            )
            self.assertEqual(self.printed()[0], printer.name)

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
        answer = self.print()
        self.assertEqual(answer.status_code, 400)
        self.assertIn("printer", str(answer.json()))
