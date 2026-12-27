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
from inventree_smart_parts.services import mapping_store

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


class ImportTestCase(SmartPartsTestCase):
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

    def search(self, term="lm358dr", supplier="lcsc"):
        response = self.client.get(
            "/api/supplier/search/",
            {"plugin": "smartparts", "supplier": supplier, "term": term},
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


class SupplierImportTest(ImportTestCase):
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
        self.assertEqual(names(), ["All distributors", "Mouser", "LCSC"])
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

    def test_wrong_links_do_not_stop_an_import(self):
        address = "https://example.com/data sheet"
        self.hits[1] = hit(datasheet_url="https://", supplier_url=address)
        self.run_import(category_id=self.category.pk)

        self.assertEqual(Part.objects.get().link, "")
        self.assertEqual(
            SupplierPart.objects.get().link, "https://example.com/data%20sheet"
        )

    def test_parameters_with_other_names_go_to_the_category(self):
        """As in the dashboard, "Voltage Rating" is "Rated Voltage" (#84)."""
        units = {"Package": "", "Rated Voltage": "V", "Tolerance": "%", "Height": "mm"}
        for name, unit in units.items():
            PartCategoryParameterTemplate.objects.create(
                category=self.category,
                template=ParameterTemplate.objects.create(name=name, units=unit),
            )
        self.hits[1].parameters = [
            PartParameter("Package / Case", "0402"),
            PartParameter("Voltage - Rated", "50V"),
            PartParameter("Tolerance", "±10%"),
            PartParameter("Colour", "Red"),
        ]
        rows = self.run_import(category_id=self.category.pk)["parameters"]

        self.assertCountEqual(
            [(row["value"], row["on_category"]) for row in rows],
            [("0402", True), ("50", True), ("10", True), ("", True), ("Red", False)],
        )
        # The dialog saves each of them
        part = Part.objects.get()
        for row in rows:
            if not row["on_category"] or not row["value"]:
                continue
            response = self.client.post(
                "/api/parameter/",
                json.dumps(
                    {
                        "model_type": "part.part",
                        "model_id": part.pk,
                        "template": row["parameter_template"],
                        "data": row["value"],
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 201, response.content)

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

    def test_a_manufacturer_part_without_a_manufacturer(self):
        part = Part.objects.create(name="LM358DR", description="Made up")
        ManufacturerPart.objects.create(part=part, manufacturer=None, MPN="LM358DR")
        self.run_import(part_id=part.pk)
        self.assertEqual(
            part.manufacturer_parts.exclude(manufacturer=None).get().MPN, "LM358DR"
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


class AllDistributorsTest(ImportTestCase):
    """The entry that asks every distributor and merges their hits."""

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("MOUSER_API_KEY", "secret-key")
        self.mouser_hits = [
            hit(
                "595-LM358DR",
                manufacturer="Texas Instruments",
                supplier_name="Mouser",
                source="mouser",
                parameters=[PartParameter("Capacitance", "100nF")],
            )
        ]
        client = patch("inventree_smart_parts.api_clients.MouserClient")
        self.mouser_mock = client.start().return_value.search
        self.mouser_mock.side_effect = lambda term: self.mouser_hits
        self.addCleanup(client.stop)

    def search_all(self, term="lm358dr"):
        return self.search(term, supplier="all")

    def import_all(self, status=200, hit_id="LM358DR|Texas Instruments", **body):
        return self.run_import(status, hit_id, supplier="all", **body)

    def test_hits_for_the_same_part_are_one_result(self):
        self.hits.append(hit("C9", manufacturer="Diodes Incorporated"))
        results = self.search_all()

        self.assertEqual(
            [(row["name"], row["sku"], row["exact"]) for row in results],
            [
                ("Texas Instruments", "LM358DR", True),
                ("Diodes Incorporated", "LM358DR", True),
                ("TI", "LM358DRG4", False),
            ],
        )
        self.assertIn("Mouser, LCSC", results[0]["description"])
        self.assertNotIn("Mouser", results[1]["description"])

    def test_one_import_adds_every_distributor(self):
        self.hits.append(hit("C9", manufacturer="Diodes Incorporated"))
        self.import_all(hit_id=self.search_all()[0]["id"], category_id=self.category.pk)

        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(ManufacturerPart.objects.count(), 1)
        self.assertEqual(
            set(SupplierPart.objects.values_list("supplier__name", "SKU")),
            {("Mouser", "595-LM358DR"), ("LCSC", "C7950")},
        )
        self.assertEqual(
            self.search_all()[0]["existing_part_id"], Part.objects.get().pk
        )

    def test_missing_distributors_are_added_to_a_part(self):
        self.run_import(category_id=self.category.pk)
        part = Part.objects.get()
        # Otherwise the dialog would offer no import
        self.assertIsNone(self.search_all()[0]["existing_part_id"])

        self.import_all(part_id=part.pk)

        self.assertEqual(ManufacturerPart.objects.count(), 1)
        self.assertEqual(
            set(part.supplier_parts.values_list("supplier__name", flat=True)),
            {"LCSC", "Mouser"},
        )

    def test_a_failing_distributor_does_not_stop_the_others(self):
        self.mouser_mock.side_effect = ValueError("down")
        self.assertEqual(self.search_all()[0]["name"], "TI")
        self.import_all(category_id=self.category.pk)
        self.assertEqual(SupplierPart.objects.get().SKU, "C7950")

        self.search_mock.side_effect = ValueError("https://x.example/secret-key/")
        response = self.client.get(
            "/api/supplier/search/",
            {"plugin": "smartparts", "supplier": "all", "term": "LM358"},
        )
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("secret-key", response.json()["error"])

    def test_the_part_is_gone(self):
        self.import_all(404, "LM358DR|Diodes", category_id=self.category.pk)


class CategoryTest(ImportTestCase):
    """The category is found if the user picks the default category."""

    def setUp(self):
        super().setUp()
        self.default = PartCategory.objects.create(name="Uncategorized")
        self.hits = [hit(category="Semiconductors > Amplifiers")]

    def import_part(self, category):
        answer = self.run_import(category_id=category.pk)
        return Part.objects.get(), answer

    def move(self, part, category):
        part = Part.objects.get(pk=part.pk)
        part.category = category
        part.save()
        self.plugin.process_event("part_part.saved", id=part.pk)

    def test_the_category_is_found(self):
        template = ParameterTemplate.objects.create(name="Capacitance", units="F")
        voltage = ParameterTemplate.objects.create(name="Supply")
        for item, value in ((template, ""), (voltage, "5 V")):
            PartCategoryParameterTemplate.objects.create(
                category=self.category, template=item, default_value=value
            )
        self.assertIn("Amplifiers", self.search()[0]["description"])
        self.hits[0].parameters.insert(0, PartParameter("Color", "red"))

        part, answer = self.import_part(self.default)

        self.assertEqual(part.category, self.category)
        self.assertEqual(
            [
                (row["name"].lower(), row["value"], row["on_category"])
                for row in answer["parameters"]
            ],
            [
                ("capacitance", "100 nF", True),
                ("supply", "5 V", True),
                ("color", "red", False),
            ],
        )

    def test_a_category_added_later_is_found(self):
        self.search()
        self.hits = [hit(category="Sensors")]
        category = PartCategory.objects.create(name="Sensors")
        self.assertEqual(self.import_part(self.default)[0].category, category)

    def test_the_choice_of_the_user_is_kept_and_learned(self):
        result = self.search()[0]
        self.assertIn("Category: Amplifiers", result["description"])
        self.assertEqual(result["id"], f"C7950|LM358DR|{self.category.pk}")
        other = PartCategory.objects.create(name="Comparators")
        self.assertEqual(self.import_part(other)[0].category, other)

        # The hit showed another category, so this was a correction
        self.assertIn("Category: Comparators", self.search()[0]["description"])
        self.assertIn(
            (
                "testuser",
                "Import dialog",
                "Category learned: Semiconductors > Amplifiers",
            ),
            self.logs(),
        )

    def test_the_suggested_category_is_not_learned(self):
        self.import_part(self.category)
        self.assertEqual(mapping_store.load(mapping_store.LEARNED_CATEGORIES), {})

    def test_the_hit_says_if_no_category_is_found(self):
        self.hits = [hit(category="Unrelated > Thing")]
        result = self.search()[0]
        self.assertIn("Category: not found", result["description"])
        self.run_import(hit_id=result["id"], category_id=self.default.pk)

    def test_the_hit_names_the_categories_if_it_is_not_certain(self):
        """The field stays empty, and the choice of the user is learned."""
        self.hits = [hit(category="Varistors")]
        resistors = PartCategory.objects.create(name="Resistors")
        PartCategory.objects.create(name="Circuit Protection")

        result = self.search()[0]
        self.assertIn(
            "Category not certain: Circuit Protection or Resistors",
            result["description"],
        )
        self.assertEqual(result["id"], "C7950|LM358DR|")

        self.import_part(resistors)
        self.assertIn("Category: Resistors", self.search()[0]["description"])

    def test_no_match_stays_in_the_default_category(self):
        self.hits = [hit(category="Unrelated > Thing")]
        self.assertEqual(self.import_part(self.default)[0].category, self.default)

    def test_a_moved_part_teaches_the_mapping(self):
        self.hits = [hit(category="Unrelated > Thing")]
        part, _ = self.import_part(self.default)
        parent = PartCategory.objects.create(name="Odd")
        target = PartCategory.objects.create(name="Things", parent=parent)

        self.assertTrue(self.plugin.wants_process_event("part_part.saved"))
        self.move(part, part.category)
        self.assertEqual(mapping_store.load(mapping_store.LEARNED_CATEGORIES), {})
        self.move(part, target)

        self.assertEqual(
            mapping_store.load(mapping_store.LEARNED_CATEGORIES),
            {"Unrelated > Thing": "Odd/Things"},
        )
        self.assertIn("Unrelated > Thing", self.logs()[0][2])
        self.hits = [hit("C2", "NE555", category="Unrelated > Thing")]
        self.run_import(hit_id="C2|NE555", category_id=self.default.pk)
        self.assertEqual(Part.objects.get(name="NE555").category, target)

        # Only the move counts, not every later save
        mapping_store.save(mapping_store.LEARNED_CATEGORIES, {})
        self.move(part, target)
        self.move(part, self.default)
        self.move(part, None)
        self.assertEqual(mapping_store.load(mapping_store.LEARNED_CATEGORIES), {})

    def test_other_parts_teach_nothing(self):
        part = Part.objects.create(name="Mine", description="Made up")
        self.move(part, self.category)
        self.plugin.process_event("part_part.saved", id=999999)
        self.assertEqual(mapping_store.load(mapping_store.LEARNED_CATEGORIES), {})
