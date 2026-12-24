"""Merge two companies that are the same."""

import json
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType

from common.models import Attachment, Note, ParameterTemplate
from company.models import (
    Address,
    Company,
    Contact,
    ManufacturerPart,
    SupplierPart,
    SupplierPriceBreak,
)
from order.models import PurchaseOrder, PurchaseOrderLineItem, SalesOrder
from stock.models import StockItem

from inventree_smart_parts.api_clients.base import PartData
from inventree_smart_parts.services.part_creator import create_part_from_data

from .test_direct_suppliers import URL, DirectSupplierTestCase


class CompanyMergeTest(DirectSupplierTestCase):
    def setUp(self):
        super().setUp()
        self.old = Company.objects.create(
            name="Wuerth Elek.", is_manufacturer=True, is_supplier=False
        )

    def url(self, target=None):
        return f"{URL}{(target or self.wurth).pk}/merge/"

    def preview(self, source=None, target=None):
        answer = self.client.get(
            self.url(target), {"source": (source or self.old).pk}
        ).json()
        return {key: value for key, value in answer.items() if value}

    def merge(self, source=None, target=None, status=200):
        answer = self.client.post(
            self.url(target),
            json.dumps({"source": (source or self.old).pk}),
            content_type="application/json",
        )
        self.assertEqual(answer.status_code, status, answer.content)
        for company in (self.wurth, self.old):
            company.refresh_from_db()
        return answer.json()

    def supply(self, item, company, sku, **fields):
        return SupplierPart.objects.create(
            part=item.part, supplier=company, SKU=sku, manufacturer_part=item, **fields
        )

    def twice(self):
        """The same part at both companies, and at a distributor."""
        kept = self.add("A1")
        old = type(kept).objects.create(
            part=kept.part, manufacturer=self.old, MPN="a1", link="https://example.com"
        )
        return kept, old

    def test_everything_moves(self):
        Company.objects.filter(pk=self.old.pk).update(is_supplier=True)
        item = self.add("B1", self.old)
        supplier_part = self.supply(item, self.old, "S1")
        order = PurchaseOrder.objects.create(supplier=self.old, reference="PO-0001")
        sale = SalesOrder.objects.create(customer=self.old, reference="SO-0001")
        contact = Contact.objects.create(company=self.old, name="Ada")
        Address.objects.create(company=self.wurth, line1="New")
        address = Address.objects.create(company=self.old, line1="Old")
        file = Attachment.objects.create(
            model_type="company", model_id=self.old.pk, link="https://example.com"
        )

        preview = self.preview()
        self.assertEqual(preview.pop("source")["name"], "Wuerth Elek.")
        self.assertEqual(preview.pop("target")["name"], "Würth Elektronik")
        self.assertEqual(
            preview,
            {
                "manufacturer_parts": 1,
                "supplier_parts": 1,
                "purchase_orders": 1,
                "other_orders": 1,
                "contacts": 1,
                "addresses": 1,
            },
        )
        self.assertTrue(type(item).objects.filter(manufacturer=self.old).exists())

        self.merge()
        for row, field in (
            (item, "manufacturer"),
            (supplier_part, "supplier"),
            (order, "supplier"),
            (sale, "customer"),
            (contact, "company"),
            (address, "company"),
        ):
            row.refresh_from_db()
            self.assertEqual(getattr(row, field), self.wurth, row)
        file.refresh_from_db()
        self.assertEqual(file.model_id, self.wurth.pk)
        self.assertEqual(self.wurth.addresses.filter(primary=True).count(), 1)
        self.assertFalse(self.old.active)
        self.assertTrue(self.wurth.is_supplier)
        self.assertEqual(self.preview().keys(), {"source", "target"})

    def test_a_part_at_both_companies_becomes_one(self):
        kept, old = self.twice()
        kept_supply = self.supply(kept, self.wurth, "A1")
        old_supply = self.supply(old, self.old, "A1", note="Ask Ada")
        distributor = Company.objects.create(name="Mouser", is_supplier=True)
        mouser = self.supply(old, distributor, "M-1")
        SupplierPriceBreak.objects.create(part=kept_supply, quantity=1, price=2)
        for quantity in (1, 10):
            SupplierPriceBreak.objects.create(
                part=old_supply, quantity=quantity, price=1
            )
        order = PurchaseOrder.objects.create(supplier=self.old, reference="PO-0001")
        ordered = PurchaseOrderLineItem.objects.create(
            order=order, part=old_supply, quantity=5
        )
        stock = StockItem.objects.create(
            part=old.part, supplier_part=old_supply, quantity=5
        )
        template = ParameterTemplate.objects.create(name="Height")
        content_type = ContentType.objects.get_for_model(old)
        old.parameters_list.create(template=template, data="5")
        for item in (kept, old):
            Note.objects.create(
                model_type=content_type, model_id=item.pk, title="x", primary=True
            )
        old_supply.assign_barcode(barcode_data="label")

        preview = self.preview()
        self.assertEqual(preview["combined_manufacturer_parts"], 1)
        self.assertEqual(preview["combined_supplier_parts"], 1)
        self.assertEqual(preview["stock_items"], 1)

        self.merge()
        for row in (kept, kept_supply, mouser, ordered, stock):
            row.refresh_from_db()
        self.assertFalse(type(old).objects.filter(pk=old.pk).exists())
        self.assertEqual(kept.link, "https://example.com")
        self.assertEqual(kept_supply.note, "Ask Ada")
        self.assertEqual(kept_supply.barcode_data, "label")
        self.assertEqual(mouser.manufacturer_part, kept)
        self.assertEqual((ordered.part, stock.supplier_part), (kept_supply,) * 2)
        prices = kept_supply.pricebreaks.order_by("quantity")
        self.assertEqual([int(row.price.amount) for row in prices], [2, 1])
        self.assertEqual(kept.parameters_list.get().data, "5")
        self.assertEqual(kept.notes_list.count(), 2)
        self.assertEqual(kept.notes_list.filter(primary=True).count(), 1)

    def test_different_packs_are_refused(self):
        kept, old = self.twice()
        self.supply(kept, self.wurth, "A1", pack_quantity="1")
        self.supply(old, self.old, "A1", pack_quantity="100")

        self.assertIn("A1", self.preview()["problems"][0])
        self.assertIn("pack", self.merge(status=400)["detail"])
        self.assertTrue(self.old.active)
        self.assertEqual(SupplierPart.objects.filter(supplier=self.old).count(), 1)

    def test_companies_that_cannot_be_merged(self):
        own = Company.objects.create(name="Us", is_internal=True)
        inactive = Company.objects.create(name="Gone", active=False)
        self.merge(self.wurth, self.wurth, status=400)
        self.merge(own, status=400)
        self.merge(target=inactive, status=400)
        self.client.post(self.url(), "{}", content_type="application/json")
        self.assertEqual(self.client.get(self.url()).status_code, 400)

    def test_an_order_keeps_its_currency(self):
        Company.objects.filter(pk=self.old.pk).update(currency="GBP")
        order = PurchaseOrder.objects.create(supplier=self.old, reference="PO-0001")
        self.merge()
        order.refresh_from_db()
        self.assertEqual(order.currency, "GBP")

    def test_direct_suppliers(self):
        """The parts of the other company can be ordered too."""
        self.switch(True)
        self.add("B1", self.old)
        answer = self.merge()
        self.assertEqual((answer["enabled"], answer["missing"]), (True, 0))
        self.assertEqual(self.skus(), ["B1"])

        # The other way round, the switch moves with the company
        ti = Company.objects.create(name="TI", is_manufacturer=True, is_supplier=False)
        self.assertTrue(self.preview(self.wurth, ti)["becomes_direct_supplier"])
        self.assertTrue(self.merge(self.wurth, ti)["enabled"])
        rows = self.client.get(URL).json()["companies"]
        self.assertEqual([row["name"] for row in rows], ["TI"])
        # SmartParts made it a supplier, so removing it takes that back
        self.assertFalse(self.switch(False, ti)["is_supplier"])

    def test_what_the_user_made_stays_active(self):
        kept, old = self.twice()
        self.switch(True)
        self.switch(False)
        self.supply(old, self.old, "A1")
        self.merge()
        self.assertEqual(self.skus(active=True), ["A1"])
        self.switch(True)
        self.switch(False)
        self.assertEqual(self.skus(active=True), ["A1"])

    def test_an_import_uses_the_company_that_stays(self):
        self.merge()
        ti = Company.objects.create(name="TI", is_manufacturer=True)
        self.merge(self.wurth, ti)

        for name in ("Wuerth Elek.", "WURTH ELECTRONICS"):
            data = PartData(mpn=f"C-{len(name)}", manufacturer=name)
            self.assertEqual(self.imported(data), ti, name)
        self.assertEqual(Company.objects.count(), 3)

        answer = self.client.post(
            URL, '{"name": "Wuerth Elek."}', content_type="application/json"
        )
        self.assertIn("merged into TI", answer.json()["detail"])

        # Who activates the company again wants to use it
        Company.objects.filter(pk=self.old.pk).update(active=True)
        data = PartData(mpn="D-1", manufacturer="Wuerth Elek.")
        self.assertEqual(self.imported(data), self.old)

    def imported(self, data):
        self.assertTrue(create_part_from_data(data).success)
        return ManufacturerPart.objects.get(MPN=data.mpn).manufacturer

    def test_nothing_is_half_done(self):
        self.add("B1", self.old)
        with patch(
            "inventree_smart_parts.services.direct_suppliers.set_state",
            side_effect=RuntimeError,
        ), self.assertRaises(RuntimeError):
            self.merge()
        self.assertEqual(self.old.manufactured_parts.count(), 1)

    def test_roles(self):
        self.user.is_superuser = False
        self.user.save()
        self.clearRoles()
        for role in ("add", "change"):
            self.assignRole(f"purchase_order.{role}")
        self.preview()
        self.merge(status=403)
        self.assignRole("purchase_order.delete")
        self.merge()
