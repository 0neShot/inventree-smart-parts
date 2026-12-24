"""Parts from InvenTree's "Import from File" are completed in the background."""

from dataclasses import replace
from unittest.mock import patch

from common.models import Parameter, ParameterTemplate
from company.models import SupplierPart
from part.models import Part

from .test_category_parameters import MoveMixin, parameters
from .test_create import CreateTestCase
from .test_import import add_part, found


def offer(mpn="LM358", manufacturer="TI", sku="C1", **fields):
    return replace(
        found(mpn, ("Resistance", "10", "kΩ"), manufacturer=manufacturer),
        supplier_name="LCSC",
        supplier_sku=sku,
        category="Resistors",
        **fields,
    )


class NewPartsTest(MoveMixin, CreateTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting("COMPLETE_NEW_PARTS", True)
        client = patch("inventree_smart_parts.api_clients.LCSCClient")
        self.search = client.start().return_value.search
        self.search.return_value = [offer()]
        self.addCleanup(client.stop)

    def add(self, name="LM358", **fields):
        """Create the part like InvenTree's importer, and let the worker run."""
        fields = {"description": "From the file", "purchaseable": True, **fields}
        part = Part.objects.create(name=name, creation_user=self.user, **fields)
        if self.plugin.wants_process_event("part_part.created"):
            self.plugin.process_event("part_part.created", id=part.pk)
        return Part.objects.get(pk=part.pk)

    def assertUntouched(self, part, reason=None):
        self.assertFalse(part.manufacturer_parts.exists())
        self.assertFalse(part.supplier_parts.exists())
        self.assertEqual(parameters(part), {})
        if reason:
            log = self.logs()[0]
            self.assertEqual(log["message"], f"Part not completed: {part.name}")
            self.assertIn(reason, log["details"])

    def logs(self):
        return self.client.get("/plugin/smartparts/api/logs/").json()["logs"]

    def test_off_by_default(self):
        self.assertFalse(self.plugin.SETTINGS["COMPLETE_NEW_PARTS"]["default"])
        self.plugin.set_setting("COMPLETE_NEW_PARTS", False)
        self.assertUntouched(self.add())
        self.search.assert_not_called()

    def test_complete(self):
        part = self.add()

        item = part.manufacturer_parts.get()
        self.assertEqual((item.MPN, item.manufacturer.name), ("LM358", "TI"))
        self.assertEqual(SupplierPart.objects.get(part=part).SKU, "C1")
        self.assertEqual(part.category, self.resistors)
        self.assertEqual(parameters(part), {"Resistance": "10 kΩ"})
        log = self.logs()[0]
        self.assertEqual(log["message"], "Part completed: LM358")
        self.assertEqual(log["user"], str(self.user))

        # From now on it is a part like the others, also when it is moved
        self.save(part, category=self.default)
        self.assertEqual(parameters(part), {})

    def test_existing_values_are_kept(self):
        self.search.return_value = [offer(datasheet_url="https://example.com/a.pdf")]
        part = self.add(category=self.default, link="https://example.com/mine")

        self.assertEqual(part.description, "From the file")
        self.assertEqual(part.link, "https://example.com/mine")
        self.assertEqual(part.category, self.default)
        self.assertTrue(part.manufacturer_parts.exists())

    def test_empty_category_parameters_are_filled_in(self):
        """InvenTree adds them to a new part without a value (#85)."""
        part = Part.objects.create(
            name="LM358",
            description="From the file",
            purchaseable=True,
            category=self.resistors,
        )
        for name, value in (("Resistance", ""), ("Tolerance", "2%")):
            Parameter.objects.create(
                content_object=part,
                template=ParameterTemplate.objects.get(name=name),
                data=value,
            )
        self.plugin.process_event("part_part.created", id=part.pk)

        self.assertEqual(parameters(part), {"Resistance": "10 kΩ", "Tolerance": "2%"})

    def test_the_mpn_can_be_the_ipn(self):
        part = self.add(name="Amplifier", IPN="LM358")
        self.assertEqual(part.name, "Amplifier")
        self.assertEqual(part.manufacturer_parts.get().MPN, "LM358")

    def test_only_an_exact_mpn(self):
        self.search.return_value = [offer("LM358DR")]
        self.assertUntouched(self.add(), "exactly LM358")
        # An order number is no MPN
        self.search.return_value = [offer("LM358DR", sku="C7950")]
        self.assertUntouched(self.add("C7950"), "exactly C7950")

    def test_several_manufacturers(self):
        self.search.return_value = [offer(), offer(manufacturer="onsemi", sku="C2")]
        self.assertUntouched(self.add(), "Several manufacturers have LM358: ")

    def test_another_part_has_the_mpn(self):
        add_part("Amplifier", "LM358")
        self.assertUntouched(self.add(), "Amplifier")

    def test_names_that_are_no_mpn(self):
        for name in ("Housing", "M3"):
            self.assertUntouched(self.add(name), "looks like an MPN")
        self.search.assert_not_called()

    def test_a_distributor_that_fails(self):
        self.search.side_effect = ValueError("Too many requests")
        self.assertUntouched(self.add(), "Too many requests")

    def test_other_parts_are_left_alone(self):
        for name, fields in (
            ("Board1", {"assembly": True}),
            ("Board2", {"purchaseable": False}),
            ("Board3", {"virtual": True}),
        ):
            self.assertUntouched(self.add(name, **fields))
        self.search.assert_not_called()
