"""What is recorded and checked when SmartParts creates something."""

import base64
import json
from dataclasses import replace
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.models.signals import post_save
from django_q.models import OrmQ

from common.models import Attachment, Note
from company.models import Company, ManufacturerPart
from part.models import Part, PartCategory
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_smart_parts.batch import importer
from inventree_smart_parts.services.part_creator import create_part_from_data

from .base import SmartPartsTestCase
from .test_import import add_part, found, parameter

try:
    from audit.models import AuditLogEntry
except ImportError:  # before InvenTree 1.7 the stock has its own history
    AuditLogEntry = None

URL = "/plugin/smartparts/"

# What the plugin lets the background worker do in steps
STEPS = {"run_batch_step", "run_value_check_step"}


def stock_history(stock):
    """Return who booked the stock, with which notes."""
    if not AuditLogEntry:
        return [(entry.user, entry.notes) for entry in stock.tracking_info.all()]
    return [
        (entry.actor, entry.notes)
        for entry in AuditLogEntry.objects.get_for_object(stock)
    ]


class CreateTestCase(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.first_name, self.user.last_name = "Ada", "Example"
        self.user.save()
        self.plugin = registry.get_plugin("smartparts")
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", False)
        for source in ("MOUSER", "DIGIKEY", "ELEMENT14", "TME"):
            self.plugin.set_setting(f"{source}_ENABLED", False)
        self.plugin.set_setting("LCSC_ENABLED", True)
        self.plugin.set_setting("DUPLICATE_ACTION", "ask")
        self.category = PartCategory.objects.create(name="Amplifiers")

    def post(self, path, body):
        return self.client.post(
            URL + path, json.dumps(body), content_type="application/json"
        )

    def create(self, mpn="LM358", **body):
        body = {"mpn": mpn, "manufacturer": "TI", "description": "Made up", **body}
        return self.post("create/", body).json()

    def batch(self, *mpns, assembly_name=""):
        """Import the MPNs and return the finished job as the batch page sees it."""
        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.side_effect = lambda mpn: found(
                mpn, ("Channels", "2")
            )
            job_id = self.upload(*mpns, assembly_name=assembly_name)
            self.run_worker()
        return self.job(job_id)

    def upload(self, *mpns, assembly_name=""):
        answer = self.client.post(
            f"{URL}batch/upload/",
            {
                "file": SimpleUploadedFile("mpn.csv", b"mpn"),
                "reviewed_rows": json.dumps([{"mpn": mpn} for mpn in mpns]),
                "create_assembly": "true" if assembly_name else "",
                "assembly_name": assembly_name,
            },
        )
        return answer.json()["job_id"]

    def run_worker(self, steps=100):
        """Do what InvenTree's background worker does with the queued steps."""
        for _ in range(steps):
            tasks = [t for t in OrmQ.objects.order_by("pk") if t.group() == "inventree"]
            tasks = [t for t in tasks if STEPS.intersection(t.args())]
            if not tasks:
                return
            registry.call_plugin_function(*tasks[0].args())
            tasks[0].delete()

    def job(self, job_id):
        return self.client.get(f"{URL}batch/status/{job_id}/").json()


class ImageTest(CreateTestCase):
    # One transparent pixel
    PNG = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgAAIAAAUAAeImBZsA"
        "AAAASUVORK5CYII="
    )

    def test_the_image_is_loaded_before_others_have_to_wait(self):
        """The transaction holds the lock that prevents duplicates (#87)."""
        level = len(connection.savepoint_ids)
        levels = []

        def download(urls):
            levels.append(len(connection.savepoint_ids))
            return b"image", ".png", "lcsc", ""

        data = replace(found(), image_url="https://example.com/a.png")
        name = "inventree_smart_parts.services.image_handler"
        with (
            patch(f"{name}.download_best_image", side_effect=download),
            patch(f"{name}.attach_image_to_part") as attach,
        ):
            create_part_from_data(data)
            self.assertEqual(attach.call_args.args[1:], (b"image", ".png", "lcsc"))
            # A part that exists already needs none
            create_part_from_data(data)

        self.assertEqual(levels, [level])

    def update_while_edited(self, mpn, **changes):
        """Import into a part that another user saves in the middle of it."""
        part = add_part(mpn)

        def edit(**kwargs):
            Part.objects.filter(pk=part.pk).update(**changes)

        post_save.connect(edit, sender=ManufacturerPart)
        self.addCleanup(post_save.disconnect, edit, sender=ManufacturerPart)
        name = "inventree_smart_parts.services.image_handler.download_best_image"
        with patch(name, return_value=(self.PNG, ".png", "lcsc", "")):
            data = replace(found(mpn), image_url="https://example.com/a.png")
            create_part_from_data(data, update_existing=True)
        post_save.disconnect(edit, sender=ManufacturerPart)
        part.refresh_from_db()
        return part

    def test_changes_made_meanwhile_are_kept(self):
        part = self.update_while_edited("LM358", keywords="edited")
        self.assertEqual(part.keywords, "edited")
        self.assertIn(f"part_{part.pk}", part.image.name)

        part = self.update_while_edited("LM324", image="part_images/own.png")
        self.assertEqual(part.image.name, "part_images/own.png")


class CompanySpellingTest(CreateTestCase):
    def manufacturer(self, name):
        create_part_from_data(replace(found(), manufacturer=name))
        return ManufacturerPart.objects.get(MPN=found().mpn).manufacturer

    def test_another_spelling_uses_the_same_company(self):
        company = Company.objects.create(name="Würth Elektronik", is_supplier=True)
        self.assertEqual(self.manufacturer("WURTH ELECTRONICS"), company)
        company.refresh_from_db()
        self.assertTrue(company.is_manufacturer)

    def test_it_does_not_guess_between_two_companies(self):
        for name in ("Würth Elektronik", "Wuerth Elektronik"):
            Company.objects.create(name=name, is_manufacturer=True)
        self.assertEqual(self.manufacturer("Wurth Elektronik").name, "Wurth Elektronik")

    def test_a_longer_name_is_another_company(self):
        Company.objects.create(name="Würth", is_manufacturer=True)
        self.assertEqual(self.manufacturer("Wurth Elektronik").name, "Wurth Elektronik")


class CreatorTest(CreateTestCase):
    def assertCreator(self, part):
        self.assertEqual(part.creation_user, self.user)
        note = Note.objects.get(
            model_type=ContentType.objects.get_for_model(Part), model_id=part.pk
        )
        self.assertIn("Created with SmartParts by Ada Example", note.content)
        self.assertEqual(note.updated_by, self.user)

    def test_dashboard(self):
        shelf = StockLocation.objects.create(name="Shelf")
        answer = self.create(
            parameters=[{"name": "Channels", "value": "2"}],
            datasheet_url="https://example.com/lm358.pdf",
            stock_quantity=5,
            stock_location_id=shelf.pk,
        )
        part = Part.objects.get(pk=answer["part_id"])

        self.assertCreator(part)
        self.assertEqual(parameter(part, "Channels").updated_by, self.user)
        self.assertEqual(Attachment.objects.get().upload_user, self.user)
        self.assertEqual(
            stock_history(StockItem.objects.get(part=part)),
            [(self.user, "Created with SmartParts by Ada Example")],
        )

    def test_update_has_no_new_creator(self):
        part = add_part("LM358", "LM358")
        self.create(
            update_existing=True,
            existing_part_id=part.pk,
            parameters=[{"name": "Channels", "value": "2"}],
        )
        part.refresh_from_db()

        self.assertIsNone(part.creation_user)
        self.assertFalse(Note.objects.exists())
        self.assertEqual(parameter(part, "Channels").updated_by, self.user)

    def test_api(self):
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found()},
        ):
            answer = self.post("api/v1/import/", {"mpn": "LM358", "auto_create": True})
        self.assertCreator(Part.objects.get(pk=answer.json()["part_id"]))

    def test_batch(self):
        job = self.batch("LM358", assembly_name="Board")

        part = Part.objects.get(name="LM358")
        self.assertCreator(part)
        if AuditLogEntry:
            entries = AuditLogEntry.objects.get_for_object(part)
            self.assertEqual({entry.actor for entry in entries}, {self.user})
        self.assertCreator(Part.objects.get(pk=job["assembly"]["part_id"]))


class LocationTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        self.shelf = StockLocation.objects.create(name="Shelf")
        self.drawer = StockLocation.objects.create(name="Drawer")

    def test_chosen_location_comes_before_the_default(self):
        self.category.default_location = self.shelf
        self.category.save()
        for mpn, chosen, expected in (
            ("LM358", None, self.shelf),
            ("NE555", self.drawer.pk, self.drawer),
        ):
            answer = self.create(
                mpn,
                category_id=self.category.pk,
                stock_quantity=5,
                stock_location_id=chosen,
            )
            stock = StockItem.objects.get(part=answer["part_id"])
            self.assertEqual(stock.location, expected)
            self.assertIn(expected.name, answer["stock"]["message"])

    def test_nothing_is_created_without_a_valid_location(self):
        building = StockLocation.objects.create(name="Building", structural=True)
        for location in (None, 99999, building.pk):
            with self.subTest(location):
                answer = self.create(stock_quantity=5, stock_location_id=location)
                self.assertFalse(answer["success"])
                self.assertIn("location", answer["message"])
        self.assertFalse(Part.objects.exists())

    def test_stock_api(self):
        part = add_part("LM358")
        body = {"part_id": part.pk, "quantity": 5}

        answer = self.post("api/stock/create/", body)
        self.assertEqual(answer.status_code, 400)
        self.assertFalse(StockItem.objects.exists())

        part.default_location = self.shelf
        part.save()
        self.assertTrue(self.post("api/stock/create/", body).json()["success"])
        self.assertEqual(StockItem.objects.get().location, self.shelf)

    def test_without_any_locations(self):
        StockLocation.objects.all().delete()
        self.assertTrue(self.create(stock_quantity=5)["stock"]["success"])


class CreateOnceTest(CreateTestCase):
    def test_existing_parts_are_not_created_again(self):
        shelf = StockLocation.objects.create(name="Shelf")
        part = add_part("Amplifier", "LM358")
        # The user may add parts, but neither see nor change them
        self.user.is_superuser = False
        self.user.save()
        self.clearRoles()
        self.assignRole("part.add")
        self.assignRole("stock.add")

        for body in ({}, {"update_existing": True}):
            answer = self.create(
                "lm358", stock_quantity=5, stock_location_id=shelf.pk, **body
            )
            self.assertFalse(answer["success"])
            self.assertEqual(answer["action"], "skipped")
            self.assertEqual(answer["part_id"], part.pk)
            self.assertIn("Amplifier", answer["message"])
        self.assertEqual(Part.objects.count(), 1)
        self.assertFalse(StockItem.objects.exists())

    def test_an_update_finds_the_part_itself(self):
        part = add_part("Amplifier", "LM358")

        result = create_part_from_data(found(), update_existing=True)

        self.assertEqual((result.action, result.part_id), ("updated", part.pk))
        self.assertEqual(Part.objects.count(), 1)

    def test_dashboard_only_updates_the_part_it_names(self):
        part = add_part("Amplifier", "LM358")

        answer = self.create(update_existing=True)

        self.assertEqual((answer["action"], answer["part_id"]), ("skipped", part.pk))

    def test_batch_updates_the_part_of_an_order_number(self):
        part = add_part("Amplifier", "LM358")
        self.plugin.set_setting("DUPLICATE_ACTION", "update")
        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.return_value = replace(
                found(), supplier_sku="C7950"
            )
            row = importer._process_single_row({"mpn": "C7950"}, 1, self.plugin)

        self.assertEqual((row.action, row.part_id), ("updated", part.pk))

    def test_assembly_is_not_created_again(self):
        self.batch("LM358", assembly_name="Board")
        job = self.batch("LM358", assembly_name="board")

        self.assertIn("already exists", job["assembly"]["errors"][0])
        self.assertEqual(Part.objects.filter(assembly=True).count(), 1)


class CompanyTest(CreateTestCase):
    """Each setting decides about its own kind of company."""

    def import_everywhere(self):
        """Import a part in each way. Returns {way: (part, message)}."""
        offer = {"supplier_name": "LCSC", "supplier_sku": "C1"}
        dashboard = self.create("DASHBOARD1", supplier_data=[offer])

        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.side_effect = lambda mpn: replace(
                found(mpn), supplier_name="LCSC", supplier_sku=f"C-{mpn}"
            )
            api = self.post("api/v1/import/", {"mpn": "API1", "auto_create": True})
            row = importer._process_single_row({"mpn": "BATCH1"}, 1, self.plugin)
        return {
            "dashboard": (dashboard["part_id"], dashboard["message"]),
            "api": (api.json()["part_id"], api.json()["message"]),
            "batch": (row.part_id, row.message),
        }

    def check(self, manufacturers, suppliers, missing):
        self.plugin.set_setting("AUTO_CREATE_MANUFACTURERS", manufacturers)
        self.plugin.set_setting("AUTO_CREATE_SUPPLIERS", suppliers)
        for way, (part_id, message) in self.import_everywhere().items():
            with self.subTest(way):
                part = Part.objects.get(pk=part_id)
                self.assertEqual(part.manufacturer_parts.count(), int(manufacturers))
                self.assertEqual(part.supplier_parts.count(), int(suppliers))
                self.assertIn(f"There is no {missing} in InvenTree", message)
        self.assertEqual(Company.objects.filter(name="TI").exists(), manufacturers)
        self.assertEqual(Company.objects.filter(name="LCSC").exists(), suppliers)

    def test_only_manufacturers(self):
        self.check(True, False, "supplier 'LCSC'")

    def test_only_suppliers(self):
        self.check(False, True, "manufacturer 'TI'")
