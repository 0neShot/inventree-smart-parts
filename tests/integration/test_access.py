"""Who can see and change what through the plugin."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory

from part.models import Part
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_smart_parts.core import _serve_media

from .base import SmartPartsTestCase
from .test_import import found

URL = "/plugin/smartparts/"


class AccessTest(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.part = Part.objects.create(name="LM358", description="Made up")
        self.location = StockLocation.objects.create(name="Shelf")
        self.stock = StockItem.objects.create(
            part=self.part, location=self.location, quantity=1
        )
        self.admin = get_user_model().objects.create_superuser("boss", password="x")
        nobody = get_user_model().objects.create_user("nobody", password="x")
        self.nobody = Client()
        self.nobody.force_login(nobody)

    def post(self, client, path, body, **headers):
        return client.post(
            f"{URL}{path}", json.dumps(body), content_type="application/json", **headers
        )

    def test_reading_needs_a_login_and_a_role(self):
        admin = Client()
        admin.force_login(self.admin)
        for path in (
            "api/logs/",
            "api/category/parameters/",
            f"api/barcode/lookup/?barcode=%7B%22part%22:{self.part.pk}%7D",
            f"api/barcode/lookup/?barcode=%7B%22stockitem%22:{self.stock.pk}%7D",
            "api/barcode/lookup/?mpn=LM358",
        ):
            with self.subTest(path):
                self.assertIn(Client().get(URL + path).status_code, (302, 401))
                self.assertEqual(self.nobody.get(URL + path).status_code, 403)
                self.assertEqual(admin.get(URL + path).status_code, 200)

    def test_a_role_that_can_add_parts_cannot_do_everything(self):
        self.assignRole("part.add")
        body = {"mpn": "LM358", "auto_create": True}
        path = "inventree_smart_parts.services.part_search.search_sources"

        with patch(path, return_value={"lcsc": found("LM358")}):
            answer = self.post(self.client, "api/v1/import/", body)
            self.assertEqual(answer.status_code, 200)

        stock = f"api/v1/receive-stock/{self.part.pk}/"
        self.assertEqual(
            self.post(self.client, stock, {"quantity": 5}).status_code, 403
        )
        self.clearRoles()
        self.assignRole("part.view")
        answer = self.post(self.client, "api/v1/import/", body)
        self.assertEqual(answer.status_code, 403)

    def test_api_token(self):
        admin = Client()
        admin.force_login(self.admin)
        token = admin.get("/api/user/token/", {"name": "script"}).json()["token"]
        script = Client(enforce_csrf_checks=True)
        header = {"HTTP_AUTHORIZATION": f"Token {token}"}

        answer = self.post(script, "api/v1/import/", {"mpn": ""}, **header)
        self.assertEqual(answer.json(), {"error": "mpn is required"})
        answer = self.post(script, "api/v1/raw-lookup/", {"mpn": ""}, **header)
        self.assertEqual(answer.json(), {"error": "mpn is required"})

        wrong = {"HTTP_AUTHORIZATION": "Token wrong"}
        answer = self.post(script, "api/v1/import/", {"mpn": ""}, **wrong)
        self.assertIn(answer.status_code, (302, 401))

    def test_other_websites_cannot_post(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)

        self.assertEqual(
            self.post(browser, "api/v1/import/", {"mpn": ""}).status_code, 403
        )
        browser.cookies["csrftoken"] = "a" * 32
        answer = self.post(
            browser, "api/v1/import/", {"mpn": ""}, HTTP_X_CSRFTOKEN="a" * 32
        )
        self.assertEqual(answer.status_code, 400)

    def test_a_header_does_not_replace_the_csrf_token_of_a_login(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        answer = self.post(
            browser, "api/v1/import/", {"mpn": ""}, HTTP_AUTHORIZATION="Token wrong"
        )
        self.assertEqual(answer.status_code, 403)

    def test_unusual_requests_get_an_explanation(self):
        client = Client()
        client.force_login(self.admin)
        for path in ("api/v1/import/", "api/v1/raw-lookup/"):
            for body in ([], "text", None, {"mpn": None}, {"mpn": ["LM358"]}):
                with self.subTest(path, body=body):
                    answer = self.post(client, path, body)
                    self.assertEqual(answer.status_code, 400)
                    self.assertIn("error", answer.json())
        for body in ([], {"category_id": [1]}, {"attributes": 5}):
            with self.subTest(body=body):
                answer = self.post(client, "api/category/parameters/", body)
                self.assertIn(answer.status_code, (400, 404))
        self.assertEqual(client.get(f"{URL}batch/status/²/").status_code, 404)

    def test_media_needs_a_login(self):
        self.assertIn(Client().get("/media/attachments/a.txt").status_code, (302, 401))

    def test_uploaded_pages_are_not_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in (
                "attachments/a.html",
                "part_images/a.svg",
                "part_images/a.png",
            ):
                file = Path(folder, name)
                file.parent.mkdir(exist_ok=True)
                file.write_text("<script></script>")
            for path, is_download in (
                ("attachments/a.html", True),
                ("/attachments/a.html", True),
                ("./attachments/a.html", True),
                ("part_images/../attachments/a.html", True),
                ("part_images/a.svg", True),
                ("part_images/a.png", False),
            ):
                with self.subTest(path):
                    request = RequestFactory().get("/media/")
                    answer = _serve_media(request, path, document_root=folder)
                    self.assertEqual(
                        answer.get("Content-Disposition") == "attachment", is_download
                    )

    def test_keys_are_not_shown(self):
        plugin = registry.get_plugin("smartparts")
        for key in plugin.SETTINGS:
            if key.endswith(("_KEY", "_SECRET", "_TOKEN", "_ID")):
                with self.subTest(key):
                    self.assertTrue(plugin.SETTINGS[key].get("protected"))


class LinkedBarcodeTest(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.part = Part.objects.create(name="LM358", description="Made up")
        self.stock = StockItem.objects.create(part=self.part, quantity=1)

    def test_short_code_in_lookup(self):
        answer = self.client.get(
            f"{URL}api/barcode/lookup/", {"barcode": f"INV-PA{self.part.pk}"}
        ).json()

        self.assertEqual(answer["part_id"], self.part.pk)

    def test_native_scan(self):
        answer = self.client.post("/api/barcode/", {"barcode": "LM358"}).json()

        self.assertEqual(answer["part"]["pk"], self.part.pk)

    def test_scan_without_a_role(self):
        self.user.is_superuser = False
        self.user.save()
        self.stock.assign_barcode(barcode_data="MY-LABEL-1")

        answer = self.client.post("/api/barcode/", {"barcode": "LM358"})
        self.assertEqual(answer.status_code, 403)
        answer = self.client.post("/api/barcode/", {"barcode": "MY-LABEL-1"})
        self.assertEqual(answer.status_code, 403)
