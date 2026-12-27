"""What is recorded and checked when SmartParts creates something."""

import base64
import io
import json
from dataclasses import replace
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.models.signals import post_save
from django_q.models import OrmQ
from PIL import Image
from requests import Response

from common.models import Attachment, Note
from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategory
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_smart_parts.batch import importer, jobs
from inventree_smart_parts.services.data_merger import merge_part_data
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
        """Create a part by API with what the distributor has. Returns the answer."""
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found(mpn, ("Channels", "2"))},
        ):
            body = {"mpn": mpn, "auto_create": True, **body}
            return self.post("api/v1/import/", body).json()

    def receive(self, part_id, **body):
        body = {"quantity": 5, **body}
        return self.post(f"api/v1/receive-stock/{part_id}/", body)

    def batch(self, *mpns):
        """Create the parts in the background and return the finished job."""
        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.side_effect = found
            job_id = self.start(*mpns)
            self.run_worker()
        return self.job(job_id)

    def start(self, *mpns):
        rows = [{"mpn": mpn, "manufacturer": ""} for mpn in mpns]
        return jobs.start(rows, self.user, file_name="bom.csv")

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


class LinkTest(CreateTestCase):
    def test_wrong_links_do_not_stop_a_part(self):
        good = "https://example.com/lm358.pdf"
        for address, expected in (
            (
                "https://example.com/data sheet.pdf ",
                "https://example.com/data%20sheet.pdf",
            ),
            (
                "https://example.com/a%20b.pdf?x=1&y=2",
                "https://example.com/a%20b.pdf?x=1&y=2",
            ),
            ("//example.com/a.pdf", "https://example.com/a.pdf"),
            ("https://", good),
            ("https://wrong_host/a.pdf", good),
        ):
            with self.subTest(address):
                data = found(f"X{len(address)}")
                data.datasheet_url = data.supplier_url = address
                data.supplier_name, data.supplier_sku = "LCSC", f"C{len(address)}"
                data.raw_data = {
                    "source_datasheet_urls": [{"source": "lcsc", "url": good}],
                    "supplier_data": [
                        {
                            "supplier_name": "LCSC",
                            "supplier_sku": data.supplier_sku,
                            "supplier_url": address,
                        }
                    ],
                }
                result = create_part_from_data(data, self.category.pk)
                self.assertTrue(result.success, result.message)
                part = Part.objects.get(pk=result.part_id)
                self.assertEqual(part.link, expected)
                usable = "" if expected == good else expected
                self.assertEqual(SupplierPart.objects.get(part=part).link, usable)
                self.assertEqual(ManufacturerPart.objects.get(part=part).link, usable)

    def test_a_wrong_link_without_another_one_is_left_out(self):
        data = found("LM358")
        data.datasheet_url = "https://"
        result = create_part_from_data(data, self.category.pk)
        self.assertTrue(result.success, result.message)
        self.assertEqual(Part.objects.get().link, "")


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

    def test_the_next_distributor_is_asked_if_an_image_is_unusable(self):
        file = io.BytesIO()
        Image.effect_noise((64, 64), 50).save(file, "PNG")
        png = file.getvalue()
        svg = b"<svg xmlns='http://www.w3.org/2000/svg'>" + b" " * 600 + b"</svg>"
        answers = {
            "https://a.example.com/a.png": (png[:16] + b" " * 600, "image/png"),
            "https://b.example.com/b.svg": (svg, "image/svg+xml"),
            "https://c.example.com/c.png": (png, "image/png"),
        }

        def get(session, url, **kwargs):
            response = Response()
            response.status_code = 200
            content, response.headers["content-type"] = answers[url]
            response.raw = io.BytesIO(content)
            return response

        offers = [
            replace(found(), source=source, image_url=url)
            for source, url in zip(("mouser", "lcsc", "tme"), answers)
        ]
        with patch("requests.Session.get", get):
            merged = merge_part_data(offers, ["mouser", "lcsc", "tme"])
            result = create_part_from_data(merged)
            part = Part.objects.get(pk=result.part_id)
            self.assertTrue(part.image.name.endswith(".png"), part.image.name)

            # Without a usable image the part has none, not a broken one
            offers = [replace(offer, mpn="LM324") for offer in offers[:2]]
            result = create_part_from_data(merge_part_data(offers, ["mouser", "lcsc"]))
            self.assertFalse(Part.objects.get(pk=result.part_id).image)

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

    def test_everything_that_is_created(self):
        shelf = StockLocation.objects.create(name="Shelf")
        data = replace(
            found("LM358", ("Channels", "2")),
            datasheet_url="https://example.com/lm358.pdf",
        )
        result = create_part_from_data(data, user=self.user)
        part = Part.objects.get(pk=result.part_id)
        self.receive(part.pk, location=shelf.pk)

        self.assertCreator(part)
        self.assertEqual(parameter(part, "Channels").updated_by, self.user)
        self.assertEqual(Attachment.objects.get().upload_user, self.user)
        self.assertEqual(
            stock_history(StockItem.objects.get(part=part)),
            [(self.user, "Created with SmartParts by Ada Example")],
        )

    def test_update_has_no_new_creator(self):
        part = add_part("LM358", "LM358")
        self.assertEqual(self.create(update_existing=True)["action"], "updated")
        part.refresh_from_db()

        self.assertIsNone(part.creation_user)
        self.assertFalse(Note.objects.exists())
        self.assertEqual(part.parameters_list.get().updated_by, self.user)

    def test_api(self):
        self.assertCreator(Part.objects.get(pk=self.create()["part_id"]))

    def test_batch(self):
        self.batch("LM358")

        part = Part.objects.get(name="LM358")
        self.assertCreator(part)
        if AuditLogEntry:
            entries = AuditLogEntry.objects.get_for_object(part)
            self.assertEqual({entry.actor for entry in entries}, {self.user})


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
            part = add_part(mpn)
            part.category = self.category
            part.save()
            answer = self.receive(part.pk, location=chosen).json()
            stock = StockItem.objects.get(part=part)
            self.assertEqual(stock.location, expected)
            self.assertIn(expected.name, answer["message"])

    def test_nothing_is_booked_without_a_valid_location(self):
        building = StockLocation.objects.create(name="Building", structural=True)
        part = add_part("LM358")
        for location in (None, 99999, building.pk):
            with self.subTest(location):
                answer = self.receive(part.pk, location=location)
                self.assertEqual(answer.status_code, 400)
                self.assertIn("location", str(answer.json()))
        self.assertFalse(StockItem.objects.exists())

    def test_location_of_the_part(self):
        part = add_part("LM358")
        part.default_location = self.shelf
        part.save()
        self.assertEqual(self.receive(part.pk).status_code, 200)
        self.assertEqual(StockItem.objects.get().location, self.shelf)

    def test_without_any_locations(self):
        StockLocation.objects.all().delete()
        self.assertEqual(self.receive(add_part("LM358").pk).status_code, 200)


class CreateOnceTest(CreateTestCase):
    def test_existing_parts_are_not_created_again(self):
        part = add_part("Amplifier", "LM358")
        # The user may add parts, but neither see nor change them
        self.user.is_superuser = False
        self.user.save()
        self.clearRoles()
        self.assignRole("part.add")

        answer = self.create("lm358")
        self.assertFalse(answer["created"])
        self.assertEqual(answer["action"], "skipped")
        self.assertEqual(answer["part_id"], part.pk)
        self.assertIn("Amplifier", answer["message"])
        self.assertEqual(Part.objects.count(), 1)

    def test_an_update_finds_the_part_itself(self):
        part = add_part("Amplifier", "LM358")

        result = create_part_from_data(found(), update_existing=True)

        self.assertEqual((result.action, result.part_id), ("updated", part.pk))
        self.assertEqual(Part.objects.count(), 1)

    def test_batch_updates_the_part_of_an_order_number(self):
        part = add_part("Amplifier", "LM358")
        self.plugin.set_setting("DUPLICATE_ACTION", "update")
        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.return_value = replace(
                found(), supplier_sku="C7950"
            )
            row = importer._process_single_row({"mpn": "C7950"}, 1, self.plugin)

        self.assertEqual((row.action, row.part_id), ("updated", part.pk))


class CompanyTest(CreateTestCase):
    """Each setting decides about its own kind of company."""

    def import_everywhere(self):
        """Import a part in each way. Returns {way: (part, message)}."""
        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            client.return_value.search_by_mpn.side_effect = lambda mpn: replace(
                found(mpn), supplier_name="LCSC", supplier_sku=f"C-{mpn}"
            )
            api = self.post("api/v1/import/", {"mpn": "API1", "auto_create": True})
            row = importer._process_single_row({"mpn": "BATCH1"}, 1, self.plugin)
        return {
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
