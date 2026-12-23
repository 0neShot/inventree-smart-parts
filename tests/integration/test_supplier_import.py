"""The distributors in InvenTree's own dialog for importing supplier parts."""

import json
import os
import tempfile
from unittest import skipIf
from unittest.mock import patch

from common.models import Note, Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart, SupplierPart
from InvenTree.version import inventreeVersionTuple
from part.models import Part, PartCategory, PartCategoryParameterTemplate
from plugin import registry

from inventree_smart_parts.api_clients.base import PartData, PartParameter, PriceBreak

from .base import SmartPartsTestCase


def hit(sku="C7950", mpn="LM358DR", **fields):
    return PartData(
        **{
            "mpn": mpn,
            "manufacturer": "TI",
            "description": "Amplifier",
            "name": f"TI {mpn}",
            "supplier_name": "LCSC",
            "supplier_sku": sku,
            "supplier_url": f"https://example.com/{sku}",
            "source": "lcsc",
            "price_breaks": [
                PriceBreak(100, 0.0004, "USD"),
                PriceBreak(5, 0.25, "USD"),
            ],
            "parameters": [
                PartParameter("Capacitance", "100nF"),
                PartParameter("Tolerance", "-"),
            ],
            **fields,
        }
    )


class SupplierImportTest(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.plugin = registry.get_plugin("smartparts")
        self.category = PartCategory.objects.create(name="Amplifiers")
        self.hits = [hit("C1", "LM358DRG4"), hit()]

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = patch.dict(
            os.environ, {"INVENTREE_CONFIG_FILE": f"{folder.name}/config.yaml"}
        )
        config.start()
        self.addCleanup(config.stop)

        client = patch("inventree_smart_parts.api_clients.LCSCClient")
        self.search_mock = client.start().return_value.search
        self.search_mock.side_effect = lambda term: self.hits
        self.addCleanup(client.stop)

    def search(self, term="lm358dr"):
        response = self.client.get(
            "/api/supplier/search/",
            {"plugin": "smartparts", "supplier": "lcsc", "term": term},
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def run_import(self, status=200, hit_id="C7950|LM358DR", **body):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/api/supplier/import/",
                json.dumps(
                    {
                        "plugin": "smartparts",
                        "supplier": "lcsc",
                        "part_import_id": hit_id,
                        **body,
                    }
                ),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def logs(self):
        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        return [(log["user"], log["source"], log["message"]) for log in logs]

    def test_only_usable_distributors_are_listed(self):
        def names():
            return [
                row["supplier_name"]
                for row in self.client.get("/api/supplier/list/").json()
                if row["plugin_slug"] == "smartparts"
            ]

        # Mouser and DigiKey are enabled by default, but have no keys
        self.assertEqual(names(), ["LCSC"])
        self.plugin.set_setting("MOUSER_API_KEY", "key")
        self.assertEqual(names(), ["Mouser", "LCSC"])
        self.plugin.set_setting("LCSC_ENABLED", False)
        self.assertEqual(names(), ["Mouser"])

    def test_the_plugin_needs_no_supplier_setting(self):
        self.assertNotIn("SUPPLIER", self.plugin.settings)

    def test_search(self):
        self.hits.append(hit(sku=""))
        results = self.search()

        self.assertEqual([row["sku"] for row in results], ["C7950", "C1"])
        self.assertEqual([row["exact"] for row in results], [True, False])
        self.assertEqual(results[0]["price"], "5+: 0.25 USD")
        self.assertIsNone(results[0]["existing_part_id"])
        self.assertTrue(self.search("c7950")[0]["exact"])

    def test_an_error_does_not_show_the_keys(self):
        self.plugin.set_setting("MOUSER_API_KEY", "secret-key")
        self.search_mock.side_effect = ValueError("https://x.example/secret-key/ down")
        response = self.client.get(
            "/api/supplier/search/",
            {"plugin": "smartparts", "supplier": "lcsc", "term": "LM358"},
        )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"], "https://x.example/***/ down")

    def test_import_a_new_part(self):
        template = ParameterTemplate.objects.create(name="Capacitance", units="F")
        PartCategoryParameterTemplate.objects.create(
            category=self.category, template=template
        )
        answer = self.run_import(category_id=self.category.pk)

        part = Part.objects.get()
        self.assertEqual((part.name, part.category), ("LM358DR", self.category))
        self.assertEqual(part.creation_user, self.user)
        supplier_part = SupplierPart.objects.get()
        self.assertEqual(supplier_part.SKU, "C7950")
        self.assertEqual(supplier_part.manufacturer_part.MPN, "LM358DR")
        self.assertEqual(supplier_part.pricebreaks.count(), 2)

        # The dialog creates the parameters itself, once the user has picked them
        self.assertEqual(Parameter.objects.count(), 0)
        self.assertEqual(
            [(row["name"].lower(), row["value"]) for row in answer["parameters"]],
            [("capacitance", "100 nF")],
        )
        self.assertEqual(answer["parameters"][0]["parameter_template"], template.pk)
        self.assertEqual(
            self.logs(), [("testuser", "Import dialog", "Part created: LM358DR")]
        )
        self.assertEqual(self.search()[0]["existing_part_id"], part.pk)

    def test_a_part_is_not_created_twice(self):
        part = Part.objects.create(name="LM358DR", description="Made up")
        # The dialog hides its import button for hits with an existing part, also
        # when it was opened to add the supplier part to that very part
        self.assertIsNone(self.search()[0]["existing_part_id"])

        answer = self.run_import(500, category_id=self.category.pk)

        self.assertIn(f"'LM358DR' (ID {part.pk}) already exists", answer["detail"])
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(self.logs(), [])

    def test_add_to_an_existing_part(self):
        part = Part.objects.create(name="Amplifier", description="Made up")
        company = Company.objects.create(name="Texas Instruments", is_manufacturer=True)
        existing = ManufacturerPart.objects.create(
            part=part, manufacturer=company, MPN="LM358DR"
        )

        answer = self.run_import(part_id=part.pk)

        self.assertEqual(answer["manufacturer_part_id"], existing.pk)
        supplier_part = SupplierPart.objects.get()
        self.assertEqual(supplier_part.part, part)
        self.assertEqual(supplier_part.manufacturer_part, existing)
        self.assertFalse(Company.objects.filter(name="TI").exists())
        self.assertEqual(Part.objects.count(), 1)

        self.run_import(part_id=part.pk)
        self.assertEqual(SupplierPart.objects.count(), 1)
        self.assertEqual(len(self.logs()), 1)
        self.assertEqual(
            self.logs()[0][1:], ("Import dialog", "Supplier parts added: Amplifier")
        )

    @skipIf(
        tuple(inventreeVersionTuple()[:2]) < (1, 7), "InvenTree does not tell the user"
    )
    def test_the_user_is_recorded(self):
        part = Part.objects.create(name="Amplifier", description="Made up")
        self.run_import(part_id=part.pk)

        self.assertIn("testuser", Note.objects.latest("pk").content)
        self.assertEqual(self.logs()[0][0], "testuser")

    def test_the_part_is_searched_again_by_order_number_and_mpn(self):
        # element14 does not find its own order numbers
        self.search_mock.side_effect = lambda term: (
            self.hits if term == "LM358DR" else []
        )
        self.run_import(category_id=self.category.pk)

        self.run_import(404, hit_id="C2|LM358DR", category_id=self.category.pk)
        self.assertEqual(Part.objects.count(), 1)

    def test_nothing_is_left_after_an_error(self):
        self.plugin.set_setting("AUTO_CREATE_SUPPLIERS", False)
        Company.objects.create(name="TI", is_manufacturer=True)

        answer = self.run_import(500, category_id=self.category.pk)

        self.assertIn("no supplier 'LCSC'", answer["detail"])
        self.assertEqual(Part.objects.count(), 0)
        self.assertEqual(self.logs(), [])

    def test_direct_supplier(self):
        wurth = Company.objects.create(
            name="Würth", is_manufacturer=True, is_supplier=True
        )
        wurth.metadata = {"smartparts": {"direct_supplier": True}}
        wurth.save()
        part = Part.objects.create(name="Coil", description="Made up")
        self.hits = [hit("C5", "7443", manufacturer="Würth")]

        self.run_import(hit_id="C5|7443", part_id=part.pk)

        self.assertEqual(
            sorted(SupplierPart.objects.values_list("supplier__name", "SKU")),
            [("LCSC", "C5"), ("Würth", "7443")],
        )
