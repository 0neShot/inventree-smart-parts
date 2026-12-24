"""The same MPN from another manufacturer is a different part, but nobody is surprised."""

import json
from dataclasses import replace
from unittest.mock import patch

from company.models import ManufacturerPart
from part.models import Part

from inventree_smart_parts.batch import importer
from inventree_smart_parts.services import part_check
from inventree_smart_parts.services.duplicate_checker import check_duplicate
from inventree_smart_parts.services.part_creator import create_part_from_data

from .test_create import CreateTestCase
from .test_import import add_part, found
from .test_supplier_import import ImportTestCase, hit

URL = "/plugin/smartparts/"


def manufacturers():
    return sorted(
        ManufacturerPart.objects.filter(MPN="LM358").values_list(
            "part", "manufacturer__name"
        )
    )


class SeparatePartTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        self.other = add_part("LM358", "LM358", "Diodes")

    def create(self, **options):
        return create_part_from_data(found(), user=self.user, **options)

    def test_only_after_the_user_has_agreed(self):
        for update in (False, True):
            with self.subTest(update=update):
                result = self.create(update_existing=update)
                self.assertEqual(
                    (result.action, result.part_id, result.other_manufacturer),
                    ("skipped", self.other.pk, "Diodes"),
                )
                self.assertIn("from Diodes has the same MPN", result.message)
        self.assertEqual(manufacturers(), [(self.other.pk, "Diodes")])

        result = self.create(separate_part=True)

        self.assertEqual(result.action, "created", result.message)
        self.assertEqual(
            manufacturers(), [(self.other.pk, "Diodes"), (result.part_id, "TI")]
        )
        # From then on there is a part of this manufacturer
        again = self.create(separate_part=True)
        self.assertEqual((again.action, again.part_id), ("skipped", result.part_id))
        self.assertEqual(again.other_manufacturer, "")
        self.assertEqual(
            self.create(update_existing=True, separate_part=True).part_id,
            result.part_id,
        )

    def test_a_part_the_user_has_chosen_is_updated(self):
        result = self.create(update_existing=True, existing_part_id=self.other.pk)
        self.assertEqual((result.action, result.part_id), ("updated", self.other.pk))

    def test_no_second_part_if_it_could_be_the_same(self):
        for name, mpn, manufacturer in (
            ("Same", "LM358", "Texas Instruments"),
            ("Packaging", "LM358-TR", "TI"),
            ("LM358", None, ""),
        ):
            with self.subTest(name):
                part = add_part(name, mpn, manufacturer)
                result = self.create(separate_part=True)
                self.assertEqual((result.action, result.part_id), ("skipped", part.pk))
                Part.objects.filter(pk=part.pk).delete()

    def test_an_unknown_manufacturer_is_not_another_one(self):
        self.assertFalse(check_duplicate("LM358").other_manufacturer)
        self.other.manufacturer_parts.update(manufacturer=None)
        self.assertFalse(check_duplicate("LM358", "TI").other_manufacturer)
        self.assertEqual(self.create(separate_part=True).action, "skipped")

    def test_part_check_does_not_call_it_a_duplicate(self):
        part = Part.objects.get(pk=self.create(separate_part=True).part_id)
        self.assertEqual(part_check._duplicates(part), [])
        self.assertEqual(part_check._duplicates(self.other), [])

    def api_import(self, **body):
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found()},
        ):
            return self.client.post(
                f"{URL}api/v1/import/",
                json.dumps({"mpn": "LM358", "auto_create": True, **body}),
                content_type="application/json",
            ).json()

    def test_api(self):
        answer = self.api_import(update_existing=True)
        self.assertEqual(answer["action"], "skipped")
        self.assertEqual(answer["duplicate"]["existing_manufacturer"], "Diodes")
        self.assertTrue(answer["duplicate"]["other_manufacturer"])
        self.assertEqual(self.api_import(separate_part=True)["action"], "created")

    def test_editor(self):
        def save(**body):
            return self.client.post(
                f"{URL}create/",
                json.dumps({"mpn": "LM358", "manufacturer": "TI", **body}),
                content_type="application/json",
            ).json()

        self.assertEqual(save()["other_manufacturer"], "Diodes")
        self.assertEqual(save(separate_part=True)["action"], "created")

    def test_batch(self):
        def run(**row):
            with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
                part = replace(found(), supplier_sku="C7950")
                client.return_value.search_by_mpn.return_value = part
                client.return_value.search.return_value = [part]
                return importer._process_single_row(
                    {"mpn": "LM358", **row}, 1, self.plugin
                )

        for action in ("ask", "update"):
            self.plugin.set_setting("DUPLICATE_ACTION", action)
            for manufacturer in ("", "TI"):
                with self.subTest(action=action, manufacturer=manufacturer):
                    row = run(manufacturer=manufacturer)
                    self.assertEqual(
                        (row.status, row.part_id), ("duplicate", self.other.pk)
                    )
        self.assertIn("from Diodes has the same MPN", row.message)
        self.assertEqual(run(manufacturer="TI", separate_part=True).action, "created")


class ImportDialogTest(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.other = add_part("LM358DR", "LM358DR", "Diodes")
        self.hits = [hit()]

    def test_the_hit_names_the_other_part_and_the_import_agrees(self):
        shown = self.search()[0]
        self.assertTrue(
            shown["description"].startswith(
                f"Another part has this MPN: LM358DR (ID {self.other.pk}) from Diodes"
            )
        )
        self.assertEqual(shown["id"], "C7950|LM358DR||Diodes")
        self.assertIsNone(shown["existing_part_id"])

        self.run_import(hit_id=shown["id"], category_id=self.category.pk)

        self.assertEqual(Part.objects.filter(name="LM358DR").count(), 2)
        self.assertFalse(
            self.other.manufacturer_parts.exclude(manufacturer__name="Diodes").exists()
        )
        self.assertNotIn("Another part", self.search()[0]["description"])

    def test_a_hit_from_before_does_not_agree(self):
        answer = self.run_import(500, category_id=self.category.pk)
        self.assertIn("Search again", answer["detail"])
        self.assertEqual(Part.objects.filter(name="LM358DR").count(), 1)

    def test_nothing_to_agree_to_for_the_same_manufacturer(self):
        self.hits = [hit(manufacturer="Diodes Incorporated")]
        shown = self.search()[0]
        self.assertEqual(shown["id"], "C7950|LM358DR|")
        self.assertNotIn("Another part", shown["description"])
