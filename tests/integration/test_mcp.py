"""The tools for language models, called through the real server of inventree-mcp."""

import json
import unittest
from datetime import timedelta
from importlib.util import find_spec
from unittest.mock import patch

from django.test import Client
from django.utils import timezone

from company.models import Company, ManufacturerPart, SupplierPart
from part.models import (
    BomItem,
    Part,
    PartCategory,
    PartCategoryParameterTemplate,
)
from common.models import ParameterTemplate
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_smart_parts import mcp_tools
from inventree_smart_parts.services import part_preview

from .test_activity import LogTestCase
from .test_create import stock_history
from .test_import import add_part, found, set_parameter


@unittest.skipUnless(find_spec("inventree_mcp"), "inventree-mcp is not installed")
class McpTestCase(LogTestCase):
    def setUp(self):
        super().setUp()
        registry.set_plugin_state("inventree-mcp", True)
        self.server = registry.get_plugin("inventree-mcp")
        self.server.set_setting("MCP_READ_ONLY", False)
        self.tokens = {}
        self.shelf = StockLocation.objects.get()
        self.offers = [self.offer()]
        client = patch("inventree_smart_parts.api_clients.LCSCClient").start()
        self.addCleanup(patch.stopall)
        client.return_value.search.side_effect = lambda term: self.offers
        client.return_value.search_by_mpn.side_effect = lambda mpn: next(
            (offer for offer in self.offers if offer.is_exactly(mpn)), None
        )

    def offer(self, mpn="LM358", category="Amplifiers", **options):
        offer = found(mpn, ("Channels", "2"), ("Color", "Black"), **options)
        offer.category = category
        offer.supplier_name, offer.supplier_sku = "LCSC", f"C-{mpn}"
        return offer

    def token(self, user):
        # InvenTree shows a token only once
        if user.pk not in self.tokens:
            client = Client()
            client.force_login(user)
            answer = client.get("/api/user/token/", {"name": "mcp"}).json()
            self.tokens[user.pk] = answer["token"]
        return self.tokens[user.pk]

    def request(self, method, params, user=None):
        response = Client().post(
            "/plugin/inventree-mcp/mcp/",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}),
            content_type="application/json",
            HTTP_ACCEPT="application/json, text/event-stream",
            HTTP_AUTHORIZATION=f"Token {self.token(user or self.user)}",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["result"]

    def call(self, tool, user=None, **arguments):
        """Call a tool that must succeed."""
        result = self.request(
            "tools/call", {"name": f"smartparts_{tool}", "arguments": arguments}, user
        )
        text = result["content"][0]["text"]
        self.assertFalse(result.get("isError"), text)
        return json.loads(text)

    def refused(self, tool, user=None, **arguments):
        """Call a tool that must fail, and return the message."""
        result = self.request(
            "tools/call", {"name": f"smartparts_{tool}", "arguments": arguments}, user
        )
        self.assertTrue(result.get("isError"), result)
        return result["content"][0]["text"]

    def import_part(self, user=None, **options):
        part = self.call("find_part", user, mpn="LM358")
        return self.call(
            "import_part",
            user,
            mpn=part["mpn"],
            manufacturer=part["manufacturer"],
            category_id=part["category"]["id"],
            code=part["code"],
            **options,
        )

    def other_user(self, *roles):
        user = type(self.user).objects.create_user("grace", password="made-up")
        user.groups.add(self.group)
        for role in roles:
            self.assignRole(role)
        return user


class ServerTest(McpTestCase):
    def names(self):
        tools = self.request("tools/list", {})["tools"]
        return [t["name"] for t in tools if t["name"].startswith("smartparts_")]

    def test_tools_are_there_once_after_a_reload(self):
        names = self.names()
        self.assertEqual(len(names), len(mcp_tools.READING + mcp_tools.WRITING))
        for collect in (False, True):
            registry.reload_plugins(full_reload=True, collect=collect)
            self.assertEqual(sorted(self.names()), sorted(names))

    def test_read_only(self):
        self.server.set_setting("MCP_READ_ONLY", True)
        part = self.call("find_part", mpn="LM358")
        message = self.refused(
            "import_part",
            mpn="LM358",
            manufacturer="TI",
            category_id=self.category.pk,
            code=part["code"],
        )
        self.assertIn("read-only", message)
        self.assertFalse(Part.objects.exists())

    def test_smartparts_works_without_the_server(self):
        with patch.dict("sys.modules", {"inventree_mcp.mcp_server": None}):
            self.assertFalse(mcp_tools.register())


class ImportTest(McpTestCase):
    def test_import(self):
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", True)
        PartCategoryParameterTemplate.objects.create(
            category=self.category,
            template=ParameterTemplate.objects.create(name="Channels"),
        )
        shown = self.call("find_part", mpn="LM358")
        self.assertFalse(Part.objects.exists())
        self.assertIsNone(shown["existing_part"])
        self.assertEqual([p["name"] for p in shown["parameters"]], ["Channels"])
        self.assertEqual(len(shown["dropped_parameters"]), 1)

        answer = self.import_part()

        part = Part.objects.get()
        self.assertEqual((answer["action"], answer["part"]), ("created", part.pk))
        self.assertEqual(part.category, self.category)
        self.assertEqual(part.creation_user, self.user)
        self.assertEqual(SupplierPart.objects.get().SKU, "C-LM358")

    def test_a_part_is_not_created_twice(self):
        first = self.import_part()
        self.assertEqual(
            self.call("find_part", mpn="LM358")["existing_part"]["id"], first["part"]
        )
        second = self.import_part()
        self.assertEqual((second["action"], second["part"]), ("skipped", first["part"]))
        self.assertEqual(self.import_part(update_existing=True)["action"], "updated")
        self.assertEqual(Part.objects.count(), 1)

    def test_the_same_mpn_from_another_manufacturer(self):
        other = add_part("LM358", "LM358", "Diodes")
        shown = self.call("find_part", mpn="LM358")["existing_part"]
        self.assertEqual(
            (shown["id"], shown["manufacturer"], shown["other_manufacturer"]),
            (other.pk, "Diodes", True),
        )
        answer = self.import_part(update_existing=True)
        self.assertEqual((answer["action"], answer["part"]), ("skipped", other.pk))
        self.assertEqual(self.import_part(separate_part=True)["action"], "created")

    def test_the_code_is_only_for_what_was_shown(self):
        other = PartCategory.objects.create(name="Other")
        user = self.other_user("part.add", "part.view")
        good = {
            "mpn": "LM358",
            "manufacturer": "TI",
            "category_id": self.category.pk,
            "code": self.call("find_part", mpn="LM358")["code"],
        }
        for name, value in {
            "mpn": "LM324",
            "manufacturer": "ST",
            "category_id": other.pk,
            "code": "made-up",
            "user": user,
        }.items():
            with self.subTest(name):
                message = self.refused("import_part", **{**good, name: value})
                self.assertIn("Look the part up first", message)

        late = timezone.now() + timedelta(seconds=part_preview.CODE_SECONDS + 5)
        with patch("django.core.signing.time.time", return_value=late.timestamp()):
            self.assertFalse(
                part_preview.is_signed(
                    good["code"], self.user, "LM358", "TI", self.category.pk
                )
            )
        self.assertFalse(Part.objects.exists())
        self.assertEqual(self.call("import_part", **good)["action"], "created")

    def test_category_that_is_not_certain(self):
        self.offers = [self.offer(category="Something else")]
        shown = self.call("find_part", mpn="LM358")
        self.assertFalse(shown["category"]["certain"])
        self.assertIsNone(shown["code"])

        shown = self.call("find_part", mpn="LM358", category_id=self.category.pk)
        self.assertEqual(shown["category"]["path"], "Amplifiers")
        self.assertTrue(shown["code"])

        group = PartCategory.objects.create(name="Group", structural=True)
        self.assertIn(
            "structural", self.refused("find_part", mpn="LM358", category_id=group.pk)
        )

    def test_similar_parts_are_not_chosen(self):
        self.offers = [self.offer("LM358DR"), self.offer("LM358P")]
        shown = self.call("find_part", mpn="LM358")
        self.assertFalse(shown["found"])
        self.assertIsNone(shown["code"])
        self.assertEqual(
            [part["mpn"] for part in shown["candidates"]], ["LM358DR", "LM358P"]
        )


class UserTest(McpTestCase):
    """Who did it, and whether they may."""

    def test_two_users(self):
        grace = self.other_user("part.view", "part.add", "stock.view", "stock.add")
        part = self.import_part(grace)["part"]
        self.call("receive_stock", part_id=part, quantity=5, location_id=self.shelf.pk)
        self.call("check_part", grace, part_id=part)

        self.assertEqual(
            self.entries(),
            [
                ("grace", "MCP", "Part check"),
                ("testuser", "MCP", "Stock received: 5.0 x LM358"),
                ("grace", "MCP", "Part created: LM358"),
                ("grace", "MCP", "Part search"),
            ],
        )
        self.assertEqual(Part.objects.get().creation_user, grace)
        self.assertEqual(
            stock_history(StockItem.objects.get())[0],
            (self.user, "Created with SmartParts by Ada Example"),
        )

    def test_roles(self):
        grace = self.other_user("part.view")
        part = add_part("NE555")
        shown = self.call("find_part", grace, mpn="LM358")
        self.refused(
            "import_part",
            grace,
            mpn="LM358",
            manufacturer="TI",
            category_id=self.category.pk,
            code=shown["code"],
        )
        self.refused("receive_stock", grace, part_id=part.pk, quantity=1)
        self.refused("list_direct_suppliers", grace)

        self.assertEqual(
            self.entries()[:3],
            [
                ("grace", "MCP", "List of direct suppliers failed"),
                ("grace", "MCP", "Stock receipt failed"),
                ("grace", "MCP", "Part import failed"),
            ],
        )
        self.assertFalse(StockItem.objects.exists())


class StockTest(McpTestCase):
    def test_location(self):
        part = add_part("NE555")
        self.assertIn(
            "Choose a stock location",
            self.refused("receive_stock", part_id=part.pk, quantity=1),
        )
        part.default_location = self.shelf
        part.save()
        self.call("receive_stock", part_id=part.pk, quantity=2.5, batch="A1")
        item = StockItem.objects.get()
        self.assertEqual(
            (item.location, float(item.quantity), item.batch), (self.shelf, 2.5, "A1")
        )
        for quantity in (0, -1):
            self.refused("receive_stock", part_id=part.pk, quantity=quantity)
        self.assertEqual(StockItem.objects.count(), 1)


class CheckTest(McpTestCase):
    def problems(self, part):
        answer = self.call("check_part", part_id=part.pk)
        return {(item["kind"], item["text"]) for item in answer["problems"]}

    def test_problems(self):
        part = add_part("Amplifier", "LM358-TR")
        twin = add_part("Twin", "LM358")
        set_parameter(part, "Voltage", "V", "5 V")
        set_parameter(part, "Package", "", "-")
        # As older versions and other programs could save it
        type(part.parameters_list.first()).objects.filter(
            template__name="Voltage"
        ).update(data="many", data_numeric=None)
        for name in ("Voltage", "Channels"):
            template, _ = ParameterTemplate.objects.get_or_create(name=name)
            PartCategoryParameterTemplate.objects.create(
                category=self.category, template=template
            )
        self.assertIn(("no_category", "The part has no category"), self.problems(part))

        part.category = self.category
        part.save()
        self.assertEqual(
            self.problems(part),
            {
                ("missing_parameters", "Channels"),
                ("wrong_unit", "Voltage is 'many', which is not in V"),
                ("empty_parameter", "Package is '-'"),
                ("possible_duplicate", f"Part {twin.pk}: Twin"),
                ("cannot_be_ordered", "no_supplier_part"),
            },
        )

    def test_a_good_part(self):
        self.import_part()
        self.assertEqual(self.problems(Part.objects.get()), set())


class PurchasingTest(McpTestCase):
    def test_make_a_bom_orderable(self):
        wurth = Company.objects.create(name="Würth", is_manufacturer=True)
        board = Part.objects.create(name="Board", description="Made up", assembly=True)
        amplifier, coil = add_part("Amplifier", "LM358"), add_part("Coil")
        ManufacturerPart.objects.create(part=coil, manufacturer=wurth, MPN="7443")
        Company.objects.create(name="LCSC", is_supplier=True)
        for part in (amplifier, coil):
            BomItem.objects.create(part=board, sub_part=part, quantity=1)

        def missing():
            answer = self.call("check_bom", assembly_id=board.pk)
            return {row["name"]: row["reason"] for row in answer["missing_parts"]}

        self.assertEqual(
            missing(), {"Amplifier": "no_supplier_part", "Coil": "no_supplier_part"}
        )
        companies = self.call("list_direct_suppliers")["companies"]
        self.assertIn("Würth", [company["name"] for company in companies])
        self.call("set_direct_supplier", company_id=wurth.pk, enabled=True)
        self.assertTrue(self.call("add_direct_supplier", name="Molex")["enabled"])
        self.assertIn("already", self.refused("add_direct_supplier", name="MOLEX"))
        old = Company.objects.create(name="Wuerth", is_manufacturer=True)
        both = {"company_id": wurth.pk, "old_company_id": old.pk}
        self.assertEqual(self.call("preview_company_merge", **both)["problems"], [])
        self.assertTrue(self.call("merge_companies", **both)["enabled"])
        self.call("complete_bom", assembly_id=board.pk)
        self.assertEqual(missing(), {"Amplifier": "no_supplier_part"})

        self.server.set_setting("MCP_READ_ONLY", True)
        offers = self.call("find_offers", part_id=amplifier.pk)["offers"]
        self.server.set_setting("MCP_READ_ONLY", False)
        self.assertEqual([offer["sku"] for offer in offers], ["C-LM358"])
        self.assertIn(
            "Not offered",
            self.refused("add_offers", part_id=amplifier.pk, skus=["made-up"]),
        )
        self.call("add_offers", part_id=amplifier.pk, skus=["C-LM358"])
        self.assertEqual(missing(), {})
