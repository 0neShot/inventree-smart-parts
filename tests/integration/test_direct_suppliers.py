"""Supplier parts for manufacturers that sell their parts themselves."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from common.models import InvenTreeSetting, Note
from company.models import Company, ManufacturerPart, SupplierPart
from order.models import PurchaseOrder, PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatus
from part.models import Part
from plugin import registry

from inventree_smart_parts.api_clients.base import PartData
from inventree_smart_parts.services.part_creator import create_part_from_data

from .base import SmartPartsTestCase

URL = "/plugin/smartparts/api/v1/direct-suppliers/"


class DirectSupplierTestCase(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.wurth = Company.objects.create(
            name="Würth Elektronik", is_manufacturer=True, is_supplier=False
        )

    def add(self, mpn, company=None, **fields):
        part = Part.objects.create(name=mpn or "x", description="Made up", **fields)
        return ManufacturerPart.objects.create(
            part=part, manufacturer=company or self.wurth, MPN=mpn
        )

    def switch(self, enabled, company=None):
        response = self.client.post(
            f"{URL}{(company or self.wurth).pk}/",
            json.dumps({"enabled": enabled}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def look(self, company=None):
        response = self.client.get(f"{URL}{(company or self.wurth).pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def skus(self, **filters):
        return sorted(
            SupplierPart.objects.filter(supplier=self.wurth, **filters).values_list(
                "SKU", flat=True
            )
        )


class SwitchTest(DirectSupplierTestCase):
    def test_existing_parts_are_completed_once(self):
        first = self.add("744311100")
        self.add("744311220")
        self.add("LM358", Company.objects.create(name="TI", is_manufacturer=True))

        preview = self.look()
        self.assertFalse(preview["enabled"])
        self.assertEqual(preview["missing"], 2)
        self.assertEqual(preview["missing_parts"][0]["mpn"], "744311100")
        self.assertEqual(SupplierPart.objects.count(), 0)

        answer = self.switch(True)
        self.assertEqual((answer["created"], answer["missing"]), (2, 0))
        self.assertTrue(answer["enabled"])
        self.assertEqual(self.skus(), ["744311100", "744311220"])
        supplier_part = SupplierPart.objects.get(SKU="744311100")
        self.assertEqual(supplier_part.manufacturer_part, first)
        self.assertEqual(supplier_part.part, first.part)
        self.wurth.refresh_from_db()
        self.assertTrue(self.wurth.is_supplier)

        self.assertEqual(self.switch(True)["created"], 0)
        self.assertEqual(SupplierPart.objects.count(), 2)

    def test_the_users_supplier_parts_are_respected(self):
        self.wurth.is_supplier = True
        self.wurth.save()
        linked = self.add("A1")
        unlinked = self.add("A2")
        lower_case = self.add("A3x")
        for item, sku, manufacturer_part in (
            (linked, "W-1", linked),
            (unlinked, "W-2", None),
            (lower_case, "a3X", None),
        ):
            SupplierPart.objects.create(
                part=item.part,
                supplier=self.wurth,
                SKU=sku,
                manufacturer_part=manufacturer_part,
            )

        self.assertEqual(self.switch(True)["created"], 0)
        self.assertEqual(self.skus(), ["W-1", "W-2", "a3X"])

    def test_both_variants_of_a_part_can_be_ordered(self):
        first = self.add("A1")
        ManufacturerPart.objects.create(
            part=first.part, manufacturer=self.wurth, MPN="A2"
        )

        self.assertEqual(self.switch(True)["created"], 2)
        self.assertEqual(self.skus(), ["A1", "A2"])

    def test_parts_that_cannot_be_ordered_are_named(self):
        self.add(None)
        self.add("NOBUY", purchaseable=False)
        self.add("OLD", active=False)

        answer = self.switch(True)

        self.assertEqual((answer["created"], answer["skipped"]), (0, 3))
        self.assertEqual(
            sorted(row["reason"] for row in answer["skipped_parts"]),
            ["no_mpn", "part_inactive", "part_not_purchaseable"],
        )

    def test_many_parts_are_created_in_steps(self):
        for number in range(3):
            self.add(f"A{number}")

        # Loaded here because the registry loads the plugin again for each class
        from inventree_smart_parts.services import direct_suppliers

        with patch.object(direct_suppliers, "STEP", 2):
            first = self.switch(True)
            second = self.switch(True)

        self.assertEqual((first["created"], first["missing"]), (2, 1))
        self.assertEqual((second["created"], second["missing"]), (1, 0))

    def test_off_only_touches_what_smartparts_created(self):
        self.wurth.is_supplier = True
        self.wurth.save()
        own = self.add("OWN")
        SupplierPart.objects.create(part=own.part, supplier=self.wurth, SKU="OWN")
        for mpn in ("FREE", "ORDERED", "DONE"):
            self.add(mpn)
        self.switch(True)
        for sku, status in (
            ("ORDERED", PurchaseOrderStatus.PLACED),
            ("DONE", PurchaseOrderStatus.COMPLETE),
        ):
            order = PurchaseOrder.objects.create(
                supplier=self.wurth, reference=f"PO-{status.value:04}"
            )
            PurchaseOrderLineItem.objects.create(
                order=order, part=SupplierPart.objects.get(SKU=sku), quantity=1
            )
            PurchaseOrder.objects.filter(pk=order.pk).update(status=status.value)

        answer = self.switch(False)

        self.assertFalse(answer["enabled"])
        self.assertEqual((answer["deactivated"], answer["in_open_orders"]), (2, 1))
        self.assertEqual(self.skus(active=True), ["ORDERED", "OWN"])
        self.assertEqual(self.skus(active=False), ["DONE", "FREE"])

        answer = self.switch(True)
        self.assertEqual((answer["created"], answer["reactivated"]), (0, 2))
        self.assertEqual(self.skus(active=False), [])

    def test_a_part_the_user_deactivated_stays_inactive(self):
        self.add("A1")
        self.switch(True)
        SupplierPart.objects.update(active=False)

        self.switch(True)
        self.switch(False)
        self.switch(True)

        self.assertEqual(self.skus(active=False), ["A1"])

    def test_other_metadata_is_kept(self):
        self.wurth.metadata = {"other-plugin": {"a": 1}, "smartparts": {"b": 2}}
        self.wurth.save()

        self.switch(True)

        self.wurth.refresh_from_db()
        self.assertEqual(self.wurth.metadata["other-plugin"], {"a": 1})
        self.assertEqual(self.wurth.metadata["smartparts"]["b"], 2)

    def test_similar_names(self):
        self.add("A1")
        for name in ("Wurth Elektronik eiSos GmbH", "WUERTH ELEKTRONIK", "Vishay"):
            self.add("A1", Company.objects.create(name=name, is_manufacturer=True))

        self.assertEqual(
            sorted(row["name"] for row in self.look()["similar_companies"]),
            ["WUERTH ELEKTRONIK", "Wurth Elektronik eiSos GmbH"],
        )


class NewPartTest(DirectSupplierTestCase):
    def test_import_creates_an_orderable_part(self):
        self.switch(True)

        result = create_part_from_data(
            PartData(mpn="744311100", manufacturer="würth elektronik", source="lcsc")
        )

        supplier_part = SupplierPart.objects.get(part_id=result.part_id)
        self.assertEqual(supplier_part.SKU, "744311100")
        self.assertIn(supplier_part.pk, result.supplier_parts_created)

    def test_import_from_other_companies_is_unchanged(self):
        result = create_part_from_data(
            PartData(mpn="744311100", manufacturer="Würth Elektronik", source="lcsc")
        )

        self.assertTrue(result.success)
        self.assertEqual(SupplierPart.objects.count(), 0)

    @override_settings(
        PLUGIN_TESTING_EVENTS=True,
        PLUGIN_TESTING_EVENTS_ASYNC=False,
        TESTING_TABLE_EVENTS=True,
    )
    def test_parts_added_by_hand(self):
        InvenTreeSetting.set_setting("ENABLE_PLUGINS_EVENTS", True, None)
        self.switch(True)

        self.add("A1")
        self.add("B1", Company.objects.create(name="TI", is_manufacturer=True))

        self.assertEqual(
            list(SupplierPart.objects.values_list("SKU", flat=True)), ["A1"]
        )

    def test_the_user_is_recorded(self):
        self.add("A1")
        self.switch(True)
        part = Part.objects.create(name="A2", description="Made up")
        response = self.client.post(
            "/api/company/part/manufacturer/",
            {"part": part.pk, "manufacturer": self.wurth.pk, "MPN": "A2"},
        )
        self.assertEqual(response.status_code, 201, response.content)
        # What the background worker does, which has no current user
        registry.get_plugin("smartparts").process_event(
            "company_manufacturerpart.created", id=response.json()["pk"]
        )

        for sku in ("A1", "A2"):
            with self.subTest(sku):
                supplier_part = SupplierPart.objects.get(SKU=sku)
                note = Note.objects.get(
                    model_type__model="supplierpart", model_id=supplier_part.pk
                )
                self.assertIn("Created with SmartParts", note.content)
                try:
                    from audit.models import AuditLogEntry
                except ImportError:
                    continue  # InvenTree 1.6
                self.assertIn(self.user.username, note.content)
                entries = AuditLogEntry.objects.get_for_object(supplier_part)
                self.assertEqual({entry.actor for entry in entries}, {self.user})

    def test_a_deleted_part_is_no_error(self):
        plugin = registry.get_plugin("smartparts")
        plugin.process_event("company_manufacturerpart.created", id=999999)

    def test_answer_says_if_events_are_off(self):
        for value in (True, False):
            InvenTreeSetting.set_setting("ENABLE_PLUGINS_EVENTS", value, None)
            self.assertEqual(self.look()["events_enabled"], value)


class RouteTest(DirectSupplierTestCase):
    def test_list(self):
        self.add("A1")
        Company.objects.create(name="Customer", is_customer=True)
        self.switch(True)

        self.assertEqual(
            self.client.get(URL).json()["companies"],
            [
                {
                    "id": self.wurth.pk,
                    "name": "Würth Elektronik",
                    "enabled": True,
                    "manufacturer_parts": 1,
                    "missing": 0,
                    "similar_companies": [],
                }
            ],
        )

    def test_list_names_what_is_not_covered(self):
        self.switch(True)
        self.add("A1")
        Company.objects.create(name="Wurth Elektronik eiSos", is_manufacturer=True)

        row = self.client.get(URL).json()["companies"][0]
        self.assertEqual(row["missing"], 1)
        self.assertEqual(
            [company["name"] for company in row["similar_companies"]],
            ["Wurth Elektronik eiSos"],
        )

    def test_search_finds_other_spellings_and_kinds(self):
        self.add("A1")
        for name, fields in (
            ("Wurth Elektronik eiSos", {"is_supplier": True}),
            ("Vishay", {"is_manufacturer": True}),
            ("Würth Old", {"is_manufacturer": True, "active": False}),
        ):
            Company.objects.create(name=name, **fields)

        def search(text):
            rows = self.client.get(URL, {"search": text}).json()["companies"]
            return [(row["name"], row["same_name"]) for row in rows]

        both = [("Würth Elektronik", False), ("Wurth Elektronik eiSos", False)]
        self.assertEqual(search("würt"), both)
        self.assertEqual(search("Wuerth"), both)
        self.assertEqual(
            search("WURTH ELECTRONICS"), [("Würth Elektronik", True), both[1]]
        )
        self.assertEqual(search("嘉立创"), [])

    def test_new_company(self):
        def add(name):
            return self.client.post(
                URL, json.dumps({"name": name}), content_type="application/json"
            )

        answer = add(" Molex ")
        self.assertEqual(answer.status_code, 200, answer.content)
        company = Company.objects.get(name="Molex")
        self.assertTrue(answer.json()["enabled"])
        self.assertTrue(company.is_manufacturer and company.is_supplier)

        for name in ("molex", "WURTH ELECTRONICS", "", "x" * 101):
            with self.subTest(name):
                self.assertEqual(add(name).status_code, 400)
        self.assertIn("Würth Elektronik", add("Wurth Elektronik").json()["detail"])
        self.assertEqual(Company.objects.count(), 2)

        # Added by mistake: it is not offered for orders any more
        self.assertFalse(self.switch(False, company)["is_supplier"])
        self.switch(True, company)

        # What is imported from now on can be ordered
        self.add("A1", company)
        registry.get_plugin("smartparts").process_event(
            "company_manufacturerpart.created", id=ManufacturerPart.objects.get().pk
        )
        self.assertEqual(SupplierPart.objects.get().SKU, "A1")

    def test_a_supplier_can_become_a_direct_supplier(self):
        company = Company.objects.create(name="Molex", is_supplier=True)
        self.switch(True, company)
        company.refresh_from_db()
        self.assertTrue(company.is_manufacturer)

        self.switch(False, company)
        company.refresh_from_db()
        self.assertTrue(company.is_supplier)  # it was one before

    def test_a_removed_company_is_not_offered_for_orders(self):
        self.add("A1")

        def offered():
            answer = self.client.get("/api/company/", {"is_supplier": True})
            return len(answer.json())

        self.assertEqual(offered(), 0)
        self.switch(True)
        self.assertEqual(offered(), 1)
        self.assertFalse(self.switch(False)["is_supplier"])
        self.assertEqual(offered(), 0)

        # An order needs its supplier, also an old one
        self.assertEqual(self.switch(True)["reactivated"], 1)
        PurchaseOrder.objects.create(supplier=self.wurth, reference="PO-0001")
        self.assertTrue(self.switch(False)["is_supplier"])

    def test_wrong_requests(self):
        url = f"{URL}{self.wurth.pk}/"
        for body in ("", "[]", "{}", '{"enabled": "false"}'):
            with self.subTest(body):
                answer = self.client.post(url, body, content_type="application/json")
                self.assertEqual(answer.status_code, 400)
        self.assertEqual(self.client.get(f"{URL}999999/").status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 405)

    def test_roles(self):
        self.add("A1")
        user = get_user_model().objects.create_user("nobody", password="x")
        nobody = Client()
        nobody.force_login(user)
        url = f"{URL}{self.wurth.pk}/"

        self.assertEqual(nobody.get(URL).status_code, 403)
        self.assertEqual(nobody.get(url).status_code, 403)

        self.user.is_superuser = False
        self.user.save()
        self.assignRole("purchase_order.view")
        self.assertEqual(self.client.get(url).status_code, 200)
        answer = self.client.post(
            url, '{"enabled": true}', content_type="application/json"
        )
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(SupplierPart.objects.count(), 0)
        answer = self.client.post(URL, '{"name": "X"}', content_type="application/json")
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.purchasing_panel()["context"]["can_change"], False)

        self.assignRole("purchase_order.add")
        self.assignRole("purchase_order.change")
        self.assertEqual(self.switch(True)["created"], 1)
        self.assertEqual(self.purchasing_panel()["context"]["can_change"], True)
        self.clearRoles()
        self.assertIsNone(self.purchasing_panel())

    def purchasing_panel(self):
        """The entry under "Purchasing", as InvenTree asks for it."""
        panels = self.client.get(
            "/api/plugins/ui/features/panel/", {"target_model": "purchasing"}
        ).json()
        keys = {panel["key"]: panel for panel in panels}
        return keys.get("smartparts-direct-suppliers")

    def test_panel(self):
        customer = Company.objects.create(name="Customer", is_customer=True)

        def panels(company):
            answer = self.client.get(
                "/api/plugins/ui/features/panel/",
                {"target_model": "company", "target_id": company.pk},
            )
            return [
                panel["key"]
                for panel in answer.json()
                if panel["plugin_name"] == "smartparts"
            ]

        self.assertEqual(panels(self.wurth), ["smartparts-direct-supplier"])
        self.assertEqual(panels(customer), [])
