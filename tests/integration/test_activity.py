"""Recent Activity says who did something and how."""

import json
import os
import sys
import tempfile
import types
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client

from company.models import Company, ManufacturerPart
from part.models import BomItem, Part
from plugin import registry
from stock.models import StockLocation

from .test_create import CreateTestCase
from .test_import import add_part, found

from inventree_smart_parts.services.activity_logger import log_activity


class LogTestCase(CreateTestCase):
    """Test case with an empty activity log of its own."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = patch.dict(
            os.environ, {"INVENTREE_CONFIG_FILE": f"{folder.name}/config.yaml"}
        )
        config.start()
        self.addCleanup(config.stop)
        StockLocation.objects.create(name="Shelf")

    def entries(self, **query):
        logs = self.client.get("/plugin/smartparts/api/logs/", query).json()["logs"]
        return [(log["user"], log["source"], log["message"]) for log in logs]


class ActivityTest(LogTestCase):
    def test_user_and_way(self):
        shelf = StockLocation.objects.get()
        part = add_part("LM358")
        self.receive(part.pk, quantity=2, location=shelf.pk)
        entry = {"list": "synonyms", "name": "MLCC", "value": "Ceramic Capacitor"}
        self.post("api/v1/mapping-lists/", entry)

        self.assertEqual(
            self.entries(),
            [
                ("testuser", "Web", "Mapping list changed: synonyms"),
                ("testuser", "Web", "Stock received: 2.0 x LM358"),
            ],
        )
        self.assertEqual(self.entries(user="somebody"), [])

    def test_pages(self):
        for i in range(5):
            log_activity("INFO", f"Entry {i}", user="ada")
            log_activity("ERROR", f"Failure {i}", user="grace")

        def page(**query):
            return [message for _, _, message in self.entries(**query)]

        self.assertEqual(page(limit=2), ["Failure 4", "Entry 4"])
        self.assertEqual(page(limit=2, offset=2), ["Failure 3", "Entry 3"])
        self.assertEqual(page(limit=2, offset=4, user="ada"), ["Entry 0"])
        self.assertEqual(
            page(limit=2, offset=1, level="ERROR"), ["Failure 3", "Failure 2"]
        )
        self.assertEqual(page(limit=2, offset=10), [])
        wrong = self.client.get("/plugin/smartparts/api/logs/", {"offset": "x"})
        self.assertEqual(wrong.status_code, 400)

    def test_api_token(self):
        token = self.client.get("/api/user/token/", {"name": "script"}).json()["token"]
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found()},
        ):
            Client().post(
                "/plugin/smartparts/api/v1/import/",
                json.dumps({"mpn": "LM358", "auto_create": True}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Token {token}",
            )
        self.assertEqual(self.entries()[0], ("testuser", "API", "Part created: LM358"))

    def test_mcp(self):
        # inventree-mcp calls the views directly and binds the user meanwhile
        context = types.ModuleType("inventree_mcp.context")
        context.has_bound_identity = lambda: True
        package = types.ModuleType("inventree_mcp")
        package.context = context
        with patch.dict(
            sys.modules, {"inventree_mcp": package, "inventree_mcp.context": context}
        ):
            self.create()
        self.assertEqual(self.entries()[0], ("testuser", "MCP", "Part created: LM358"))

    def test_batch(self):
        add_part("NE555", "NE555")
        self.batch("LM358", "NE555")

        self.assertEqual(
            self.entries(),
            [
                (
                    "testuser",
                    "Batch",
                    "Batch finished: 1 created, 0 updated, 1 skipped, 0 failed",
                ),
                ("testuser", "Batch", "Part created: LM358"),
            ],
        )

    def test_supplier_parts(self):
        cache.clear()
        wurth = Company.objects.create(name="Würth", is_manufacturer=True)
        board = Part.objects.create(name="Board", description="Made up", assembly=True)
        coil, amplifier, late = (
            Part.objects.create(name=name, description="Made up")
            for name in ("Coil", "Amplifier", "Late")
        )
        BomItem.objects.create(part=board, sub_part=coil, quantity=1)
        self.post(f"api/v1/direct-suppliers/{wurth.pk}/", {"enabled": True})
        ManufacturerPart.objects.create(part=coil, manufacturer=wurth, MPN="7443")
        self.post(f"api/v1/bom-check/{board.pk}/", {})
        self.post(f"api/v1/bom-check/{board.pk}/", {})  # nothing left to do
        added = ManufacturerPart.objects.create(
            part=late, manufacturer=wurth, MPN="7444"
        )
        registry.get_plugin("smartparts").process_event(
            "company_manufacturerpart.created", id=added.pk
        )
        self.post(f"api/v1/direct-suppliers/{wurth.pk}/", {"enabled": False})
        Company.objects.create(name="LCSC", is_supplier=True)
        ManufacturerPart.objects.create(
            part=amplifier,
            manufacturer=Company.objects.create(name="TI", is_manufacturer=True),
            MPN="LM358",
        )
        offer = found()
        offer.supplier_name, offer.supplier_sku = "LCSC", "C7950"
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": offer},
        ):
            self.post(
                f"api/v1/find-suppliers/{amplifier.pk}/",
                {"add": True, "skus": ["C7950"]},
            )

        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        self.assertEqual(
            [(log["source"], log["message"], log["details"]) for log in logs],
            [
                ("Web", "Supplier parts added: Amplifier", "LCSC C7950"),
                ("Web", "Direct supplier turned off: Würth", "2 deactivated"),
                ("Event", "Supplier part created: Würth 7444", ""),
                ("Web", "Supplier parts of direct suppliers added: Board", "1 created"),
                ("Web", "Direct supplier turned on: Würth", "0 created"),
            ],
        )

    def test_only_administrators_clear_the_log(self):
        self.create()
        self.user.is_superuser = self.user.is_staff = False
        self.user.save()
        self.assignRole("part.change")
        self.assertEqual(self.post("api/logs/clear/", {}).status_code, 403)
        self.assertEqual(len(self.entries()), 2)

        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.post("api/logs/clear/", {}).status_code, 200)
        self.assertEqual(self.entries(), [("testuser", "Web", "Activity log cleared")])
