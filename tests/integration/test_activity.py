"""Recent Activity says who did something and how."""

import json
import os
import sys
import tempfile
import types
from unittest.mock import patch

from django.test import Client

from stock.models import StockLocation

from .test_create import CreateTestCase
from .test_import import add_part, found


class ActivityTest(CreateTestCase):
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

    def test_dashboard(self):
        shelf = StockLocation.objects.get()
        answer = self.create(stock_quantity=5, stock_location_id=shelf.pk)
        self.post(
            "api/stock/create/",
            {"part_id": answer["part_id"], "quantity": 2, "location_id": shelf.pk},
        )
        self.post("api/settings/synonyms/", {"value": "{}"})

        self.assertEqual(
            self.entries(),
            [
                ("testuser", "Web", "Mapping list saved: CATEGORY_SYNONYMS"),
                ("testuser", "Web", "Stock received: 2.0 x LM358"),
                ("testuser", "Web", "Stock received: 5.0 x LM358"),
                ("testuser", "Web", "Part created: LM358"),
            ],
        )
        self.assertEqual(self.entries(user="somebody"), [])
        self.assertContains(self.client.get("/plugin/smartparts/"), "testuser · Web")

    def test_api_token(self):
        token = self.client.get("/api/user/token/", {"name": "script"}).json()["token"]
        with patch(
            "inventree_smart_parts.views._run_all_api_searches",
            return_value=([found()], {"lcsc": {}}),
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
        self.batch("LM358", "NE555", assembly_name="Board")

        self.assertEqual(
            self.entries(),
            [
                (
                    "testuser",
                    "Batch",
                    "Batch finished: 1 created, 0 updated, 1 skipped, 0 failed",
                ),
                ("testuser", "Batch", "Assembly created: Board"),
                ("testuser", "Batch", "Part created: LM358"),
                (
                    "testuser",
                    "Web",
                    'Batch upload: 2 rows from mpn.csv; assembly="Board" [reviewed]',
                ),
            ],
        )

    def test_only_administrators_clear_the_log(self):
        self.create()
        self.user.is_superuser = self.user.is_staff = False
        self.user.save()
        self.assignRole("part.change")
        self.assertEqual(self.post("api/logs/clear/", {}).status_code, 403)
        self.assertEqual(len(self.entries()), 1)

        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.post("api/logs/clear/", {}).status_code, 200)
        self.assertEqual(self.entries(), [("testuser", "Web", "Activity log cleared")])
