"""The scan menu: what it offers for a label, and what it books. The cases are in #76."""

from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import Group

from company.models import Company, SupplierPart
from order.models import PurchaseOrder, PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatus
from part.models import Part, PartCategory
from stock.models import StockItem, StockLocation
from users.models import RuleSet

from inventree_smart_parts.services import mapping_store

from .test_create import CreateTestCase, stock_history
from .test_import import add_part, found

URL = "api/v1/scan/"


def label(mpn="LM358", quantity=100, batch="AB12", order="PO-0012", sku="296-1"):
    fields = [f"P{sku}", f"1P{mpn}", f"K{order}", f"Q{quantity or ''}", f"1T{batch}"]
    return "[)>\x1e06\x1d" + "\x1d".join(fields) + "\x1e\x04"


class ScanTestCase(CreateTestCase):
    def setUp(self):
        super().setUp()
        self.shelf = StockLocation.objects.create(name="Shelf")
        self.supplier = Company.objects.create(name="DigiKey", is_supplier=True)

    def known_part(self, sku="296-1", **options):
        part = add_part("LM358", "LM358")
        part.default_location = self.shelf
        part.save()
        self.supplier_part = SupplierPart.objects.create(
            part=part, supplier=self.supplier, SKU=sku, **options
        )
        return part

    def order(self, reference="PO-0012", quantity=100, status="PLACED", **options):
        order = PurchaseOrder.objects.create(
            supplier=self.supplier,
            reference=reference,
            status=PurchaseOrderStatus[status].value,
            **options,
        )
        return PurchaseOrderLineItem.objects.create(
            order=order, part=self.supplier_part, quantity=quantity
        )

    def scan(self, barcode=None, **options):
        body = {"barcode": label() if barcode is None else barcode, **options}
        return self.post(URL, body).json()

    def book(self, action, quantity=100, status=200, **options):
        body = {
            "action": action,
            "quantity": quantity,
            "batch": "AB12",
            "barcode": label(),
            **options,
        }
        response = self.post(f"{URL}book/", body)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def restrict(self, *roles):
        """Take all rights from the user except for these roles."""
        self.user.is_superuser = False
        self.user.save()
        group = Group.objects.create(name="Test")
        self.user.groups.set([group])
        for role in roles:
            name, action = role.split(".")
            rules = RuleSet.objects.get(group=group, name=name)
            setattr(rules, f"can_{action}", True)
            rules.save()


class DescribeTest(ScanTestCase):
    def test_inventree_codes_open(self):
        part = self.known_part()
        item = StockItem.objects.create(part=part, quantity=5)

        for code in (f'{{"stockitem": {item.pk}}}', f"INV-SI{item.pk}"):
            self.assertEqual(
                self.scan(code),
                {
                    "type": "open",
                    "model": "stockitem",
                    "id": item.pk,
                    "is_label": False,
                },
            )
        shelf = self.scan(f"INV-SL{self.shelf.pk}")
        self.assertEqual((shelf["model"], shelf["path"]), ("stocklocation", "Shelf"))
        self.assertEqual(self.scan("INV-SI99999"), {"type": "unknown"})

    def test_a1_one_order_without_stock(self):
        part = self.known_part()
        line = self.order()

        answer = self.scan()

        self.assertEqual(answer["type"], "menu")
        self.assertEqual(
            answer["label"],
            {
                "mpn": "LM358",
                "quantity": 100,
                "batch": "AB12",
                "sku": "296-1",
                "order": "PO-0012",
            },
        )
        self.assertEqual([item["id"] for item in answer["parts"]], [part.pk])
        self.assertEqual(answer["stock"], [])
        self.assertEqual(answer["location"]["path"], "Shelf")
        (order,) = answer["orders"]
        self.assertEqual((order["line"], order["reference"]), (line.pk, "PO-0012"))
        self.assertEqual((order["ordered"], order["open"]), (100, 100))
        self.assertTrue(order["placed"] and order["on_label"])

    def test_a2_order_and_stock(self):
        part = self.known_part()
        self.order()
        StockItem.objects.create(
            part=part, quantity=120, location=self.shelf, batch="OLD"
        )
        StockItem.objects.create(part=part, quantity=1, serial="7")

        answer = self.scan()

        self.assertEqual(len(answer["orders"]), 1)
        self.assertEqual(answer["stock_total"], 120)
        (item,) = answer["stock"]
        self.assertEqual(
            (item["quantity"], item["batch"], item["location"]), (120, "OLD", "Shelf")
        )

    def test_a3_the_order_on_the_label_comes_first(self):
        self.known_part()
        self.order("PO-0001")
        self.order("PO-0012")
        self.order("PO-0013", supplier_reference="W-77")

        def references(**options):
            orders = self.scan(label(**options))["orders"]
            return [order["reference"] for order in orders]

        self.assertEqual(references(), ["PO-0012", "PO-0001", "PO-0013"])
        self.assertEqual(references(order="w-77")[0], "PO-0013")

    def test_a6_order_that_is_not_placed(self):
        self.known_part()
        self.order(status="PENDING")

        self.assertFalse(self.scan()["orders"][0]["placed"])

    def test_packs_are_shown_as_pieces(self):
        self.known_part(pack_quantity="50")
        self.order(quantity=4)

        self.assertEqual(self.scan()["orders"][0]["open"], 200)

    def test_b4_delivered_order(self):
        self.known_part()
        line = self.order()
        self.assertIsNone(self.scan()["delivered"])
        line.received = 100
        line.save()

        answer = self.scan()

        self.assertEqual(answer["orders"], [])
        self.assertEqual(answer["delivered"]["reference"], "PO-0012")

    def test_c_unknown_part(self):
        answer = self.scan()

        self.assertEqual((answer["type"], answer["parts"]), ("menu", []))
        self.assertNotIn("orders", answer)

    def test_same_mpn_of_two_manufacturers(self):
        first = self.known_part(sku="other")
        second = add_part("LM358 ST", "LM358", "ST")

        answer = self.scan()
        self.assertEqual(
            {item["id"] for item in answer["parts"]}, {first.pk, second.pk}
        )
        self.assertNotIn("orders", answer)

        answer = self.scan(part=second.pk)
        self.assertEqual([item["id"] for item in answer["parts"]], [second.pk])
        self.assertIn("orders", answer)

        # The number of the supplier says which one it is
        answer = self.scan(label(sku="other"))
        self.assertEqual([item["id"] for item in answer["parts"]], [first.pk])

    def test_part_in_another_packaging(self):
        part = add_part("LM358D", "LM358D")

        answer = self.scan(label("LM358D-TR", sku=""))
        self.assertEqual([item["id"] for item in answer["parts"]], [part.pk])

    def test_d5_rights(self):
        self.known_part()
        self.order()
        self.restrict("part.view", "stock.view")

        answer = self.scan()

        self.assertEqual(
            answer["can"], {"book": False, "receive": False, "create": False}
        )
        self.assertEqual(answer["orders"], [])
        self.book("new", part=1, status=403)

    def test_without_the_part_role(self):
        self.restrict("stock.view")
        response = self.post(URL, {"barcode": label()})
        self.assertEqual(response.status_code, 403)

    def test_login_is_needed(self):
        self.client.logout()
        self.assertIn(self.post(URL, {"barcode": label()}).status_code, (401, 403))


class BookTest(ScanTestCase):
    def test_a1_receive(self):
        part = self.known_part()
        line = self.order()

        answer = self.book("receive", line=line.pk)

        item = StockItem.objects.get()
        self.assertEqual(answer["stock"], [item.pk])
        self.assertEqual(answer["location"], "Shelf")
        self.assertEqual((item.part, item.quantity), (part, 100))
        self.assertEqual((item.batch, item.location), ("AB12", self.shelf))
        self.assertEqual(item.purchase_order, line.order)
        line.refresh_from_db()
        self.assertEqual(line.received, 100)
        # Now the label opens the bag
        self.assertEqual(
            self.scan(),
            {"type": "open", "model": "stockitem", "id": item.pk, "is_label": True},
        )

    def test_a4_less_than_ordered(self):
        self.known_part()
        line = self.order(quantity=250)
        self.book("receive", line=line.pk)

        self.assertEqual(self.scan(another=True)["orders"][0]["open"], 150)

    def test_a5_more_than_open(self):
        self.known_part()
        line = self.order(quantity=80)

        with self.captureOnCommitCallbacks(execute=True):
            answer = self.book("receive", line=line.pk, rest_free=True)

        first, rest = (StockItem.objects.get(pk=pk) for pk in answer["stock"])
        self.assertEqual((first.quantity, rest.quantity), (80, 20))
        self.assertEqual(
            (first.purchase_order, rest.purchase_order), (line.order, None)
        )

    def test_a5_everything_on_the_order(self):
        self.known_part()
        line = self.order(quantity=80)
        self.book("receive", line=line.pk)

        line.refresh_from_db()
        self.assertEqual((line.received, StockItem.objects.count()), (100, 1))

    def test_a6_order_that_is_not_placed(self):
        self.known_part()
        line = self.order(status="PENDING")

        answer = self.book("receive", line=line.pk, status=400)
        self.assertEqual(answer["code"], "not_placed")

    def test_complete_line_is_not_received_twice(self):
        self.known_part()
        line = self.order(quantity=100)
        self.order("PO-0013")
        self.book("receive", line=line.pk)

        self.book("receive", line=line.pk, status=400)
        self.assertEqual(StockItem.objects.count(), 1)

    def test_packs(self):
        self.known_part(pack_quantity="50")
        line = self.order(quantity=4)
        self.book("receive", line=line.pk)

        line.refresh_from_db()
        self.assertEqual((line.received, StockItem.objects.get().quantity), (2, 100))

    def test_location_of_the_order(self):
        self.known_part()
        dock = StockLocation.objects.create(name="Dock")
        line = self.order(destination=dock)
        self.assertEqual(self.scan()["orders"][0]["location"]["path"], "Dock")

        self.book("receive", line=line.pk, quantity=10)
        self.book(
            "receive", line=line.pk, quantity=10, location=self.shelf.pk, another=True
        )
        self.assertEqual(
            [item.location.name for item in StockItem.objects.order_by("pk")],
            ["Dock", "Shelf"],
        )

    def test_b1_new_stock(self):
        part = self.known_part()
        self.book("new", part=part.pk)

        item = StockItem.objects.get()
        self.assertEqual((item.quantity, item.batch), (100, "AB12"))
        self.assertEqual(item.supplier_part, self.supplier_part)
        self.assertEqual(self.scan()["id"], item.pk)

    def test_b2_add_to_stock(self):
        part = self.known_part()
        item = StockItem.objects.create(part=part, quantity=120, location=self.shelf)

        answer = self.book("add", stock=item.pk)

        self.assertEqual((answer["stock"], answer["location"]), ([item.pk], "Shelf"))
        item.refresh_from_db()
        self.assertEqual(item.quantity, 220)
        self.assertEqual((self.scan()["type"], self.scan()["id"]), ("open", item.pk))
        answer = self.book("add", stock=item.pk, status=400)
        self.assertEqual(answer["code"], "already_booked")

    def test_b2_every_added_bag_is_known(self):
        """InvenTree links one code to an item, but an item can hold many bags."""
        part = self.known_part()
        self.book("new", part=part.pk)
        item = StockItem.objects.get()
        item.set_metadata("other", {"plugin": 1})
        second, third = label(batch="CD34"), label(batch="EF56")

        self.book("add", stock=item.pk, barcode=second)
        self.book("add", stock=item.pk, barcode=third)

        for code in (label(), second, third):
            self.assertEqual(self.scan(code)["id"], item.pk)
            answer = self.book("add", stock=item.pk, barcode=code, status=400)
            self.assertEqual(answer["code"], "already_booked")
        self.book("add", stock=item.pk, barcode=second, another=True)
        item.refresh_from_db()
        self.assertEqual(item.quantity, 400)
        self.assertEqual(item.metadata["other"], {"plugin": 1})

        # InvenTree's own scan and its app know the bag too
        answer = self.client.post(
            "/api/barcode/", {"barcode": second}, content_type="application/json"
        ).json()
        self.assertEqual(answer["stockitem"]["pk"], item.pk)
        self.order()
        response = self.client.post(
            "/api/barcode/po-receive/",
            {"barcode": second},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(StockItem.objects.count(), 1)

    def test_b2_a_code_that_is_only_an_mpn_is_not_linked(self):
        part = self.known_part()
        item = StockItem.objects.create(part=part, quantity=1, location=self.shelf)

        self.book("add", stock=item.pk, barcode="LM358")
        self.book("add", stock=item.pk, barcode="LM358")

        self.assertEqual(self.scan("LM358")["type"], "menu")

    def test_d3_without_a_location(self):
        part = self.known_part()
        part.default_location = None
        part.save()

        self.assertIsNone(self.scan()["location"])
        answer = self.book("new", part=part.pk, status=400)
        self.assertEqual(answer["code"], "location")
        self.book("new", part=part.pk, location=self.shelf.pk)

    def test_d4_second_bag_with_the_same_code(self):
        part = self.known_part()
        self.book("new", part=part.pk)
        first = StockItem.objects.get()

        self.assertEqual(self.scan(another=True)["type"], "menu")
        self.book("new", part=part.pk, another=True)

        self.assertEqual(StockItem.objects.count(), 2)
        self.assertEqual(self.scan()["id"], first.pk)

    def test_the_same_bag_is_not_booked_twice(self):
        """The answer to the first try can get lost, or a second tab can be open."""
        part = self.known_part()
        line = self.order(quantity=300)
        self.book("receive", line=line.pk)
        item = StockItem.objects.get()

        for action, options in (
            ("receive", {"line": line.pk}),
            ("new", {"part": part.pk}),
            ("add", {"stock": item.pk}),
        ):
            answer = self.book(action, status=400, **options)
            self.assertEqual(answer["code"], "already_booked")
        line.refresh_from_db()
        self.assertEqual(line.received, 100)
        self.assertEqual(StockItem.objects.get().quantity, 100)

        self.book("receive", line=line.pk, another=True)
        self.assertEqual(StockItem.objects.count(), 2)

    def test_two_requests_for_one_bag_at_the_same_time(self):
        """The second one waits, and must look again when it is its turn."""
        # Loading the plugins again has replaced the module
        from inventree_smart_parts.services import scan

        part = self.known_part()
        line = self.order(quantity=300)
        stock = StockItem.objects.create(part=part, quantity=1, location=self.shelf)

        def other_request():
            if not scan.booked_item(label()):
                scan.add_new(self.user, part, 100, label(), location=self.shelf.pk)

        with patch.object(scan, "_wait_for_turn", side_effect=other_request):
            for action, options in (
                ("receive", {"line": line.pk}),
                ("new", {"part": part.pk}),
                ("add", {"stock": stock.pk}),
            ):
                StockItem.objects.exclude(pk=stock.pk).delete()
                answer = self.book(action, status=400, **options)
                self.assertEqual(answer["code"], "already_booked")
            StockItem.objects.exclude(pk=stock.pk).delete()
            with self.assertRaises(scan.ScanError):
                scan.receive_by_label(self.user, label())

        line.refresh_from_db()
        stock.refresh_from_db()
        self.assertEqual((line.received, stock.quantity), (0, 1))

    def test_part_that_cannot_have_stock(self):
        part = self.known_part()
        Part.objects.filter(pk=part.pk).update(virtual=True)

        answer = self.book("new", part=part.pk, status=400)

        self.assertIn(answer["code"], ("not_booked", "inventree"))
        self.assertFalse(StockItem.objects.exists())

    def test_code_that_is_only_an_mpn_is_not_linked(self):
        part = self.known_part()
        self.book("new", part=part.pk, barcode="LM358")

        self.assertEqual(self.scan("LM358")["type"], "menu")

    def test_quantity(self):
        part = self.known_part()
        for quantity in (0, -1, "NaN", ""):
            self.book("new", part=part.pk, quantity=quantity, status=400)
        self.assertFalse(StockItem.objects.exists())

    def test_rights(self):
        self.known_part()
        line = self.order()
        self.restrict("part.view", "stock.add")

        self.book("receive", line=line.pk, status=403)
        self.assertFalse(StockItem.objects.exists())

    def test_user_is_recorded(self):
        part = self.known_part()
        self.book("receive", line=self.order().pk)
        (user, notes), *_ = stock_history(StockItem.objects.get(part=part))

        self.assertEqual(user, self.user)
        self.assertIn("Ada Example", notes)

    def test_d8_print_after_booking(self):
        part = self.known_part()
        stock = self.book("new", part=part.pk)["stock"][0]
        answer = self.post(f"{URL}print/", {"stock": stock})
        self.assertEqual(answer.json()["code"], "no_template")

        apps.get_app_config("report").create_default_labels()
        self.plugin.set_setting("DEFAULT_STOCK_LABEL", 0)
        self.plugin.set_setting("DEFAULT_PRINT_PLUGIN", "")
        answer = self.post(f"{URL}print/", {"stock": stock})
        self.assertEqual(answer.status_code, 200, answer.content)


class CreateTest(ScanTestCase):
    def setUp(self):
        super().setUp()
        offer = found("LM358", ("Channels", "2"))
        offer.category = "Chips"
        offer.supplier_name, offer.supplier_sku = "LCSC", "C1"
        client = patch("inventree_smart_parts.api_clients.LCSCClient").start()
        self.addCleanup(patch.stopall)
        client.return_value.search_by_mpn.return_value = offer
        client.return_value.search.return_value = [offer]

    def test_only_real_failures_are_named(self):
        url = f"/plugin/smartparts/{URL}search/"
        self.plugin.set_setting("TME_ENABLED", True)
        self.assertEqual(self.client.get(url, {"mpn": "LM358"}).json()["failed"], {})

        self.plugin.set_setting("TME_API_TOKEN", "token")
        self.plugin.set_setting("TME_API_SECRET", "secret")
        tme = patch("inventree_smart_parts.api_clients.TMEClient").start().return_value
        tme.search_by_mpn.return_value = found("LM358DR")
        self.assertEqual(self.client.get(url, {"mpn": "LM358"}).json()["failed"], {})

        tme.search_by_mpn.side_effect = OSError("no connection")
        failed = self.client.get(url, {"mpn": "LM358"}).json()["failed"]
        self.assertEqual(failed, {"tme": "no connection"})

    def test_search_create_and_learn(self):
        self.category.default_location = self.shelf
        self.category.save()

        url = f"/plugin/smartparts/{URL}search/"
        found = self.client.get(url, {"mpn": "LM358"}).json()
        self.assertIsNone(found["code"])
        found = self.client.get(
            url, {"mpn": "LM358", "category": self.category.pk}
        ).json()
        self.assertEqual(found["location"]["path"], "Shelf")

        body = {
            "mpn": found["mpn"],
            "manufacturer": found["manufacturer"],
            "category": self.category.pk,
            "code": found["code"],
            "learn": True,
        }
        answer = self.post(f"{URL}create/", body).json()

        part = Part.objects.get(pk=answer["part"])
        self.assertEqual((part.name, part.category), ("LM358", self.category))
        learned = mapping_store.load(mapping_store.LEARNED_CATEGORIES)
        self.assertEqual(learned.get("Chips"), "Amplifiers")
        self.assertEqual([p["id"] for p in self.scan()["parts"]], [part.pk])


class CodesTest(ScanTestCase):
    def test_codes(self):
        url = f"/plugin/smartparts/{URL}codes/"
        first = self.client.get(url, {"count": 12}).json()["codes"]
        second = self.client.get(url, {"count": 12}).json()["codes"]

        texts = {code["text"] for code in first + second}
        self.assertEqual(len(texts), 24)
        for code in first:
            self.assertRegex(code["text"], r"^SPM\d{8}$")
            self.assertEqual({len(row) for row in code["rows"]}, {len(code["rows"])})
            # A corner of a QR code
            self.assertTrue(code["rows"][0].startswith("11111110"))


class ReceiveByScanTest(ScanTestCase):
    """InvenTree's own endpoint, which its app uses."""

    def receive(self, barcode=None, status=200, **options):
        response = self.client.post(
            "/api/barcode/po-receive/",
            {"barcode": barcode or label(), **options},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_receive(self):
        self.known_part()
        line = self.order()

        answer = self.receive()

        self.assertEqual(answer["lineitem"]["pk"], line.pk)
        self.assertIn("success", answer)
        item = StockItem.objects.get()
        self.assertEqual((item.quantity, item.batch), (100, "AB12"))
        self.receive(status=400)  # the same bag again
        self.assertEqual(StockItem.objects.count(), 1)

    def test_a_label_of_another_supplier_needs_the_order(self):
        self.known_part(sku="other")
        order = self.order("PO-0099").order
        foreign = label(order="", sku="C1")

        self.receive(foreign, status=400)
        self.assertFalse(StockItem.objects.exists())
        self.receive(foreign, purchase_order=order.pk)
        self.assertEqual(StockItem.objects.count(), 1)

    def test_missing_quantity_is_asked(self):
        self.known_part()
        self.order()

        answer = self.receive(label(quantity=None))
        self.assertIn("action_required", answer)
        self.assertFalse(StockItem.objects.exists())

    def test_inventree_finds_the_part(self):
        part = self.known_part()
        answer = self.client.post(
            "/api/barcode/", {"barcode": label()}, content_type="application/json"
        ).json()
        self.assertEqual(answer["part"]["pk"], part.pk)
