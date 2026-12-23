"""Checks the way of a scan from the request to the part."""

from company.models import Company, SupplierPart
from part.models import Part

from .base import SmartPartsTestCase

LCSC = "{pbn:PICK2009291337,on:SO2009291337,pc:C312270,pm:ST-1-102,qty:2,mc:}"


class BarcodeApiTest(SmartPartsTestCase):
    roles = ["part.view"]

    def lookup(self, barcode):
        return self.client.post(
            "/plugin/smartparts/api/barcode/lookup/",
            {"barcode": barcode},
            content_type="application/json",
        ).json()

    def test_parse_keeps_control_characters(self):
        response = self.client.get(
            "/plugin/smartparts/api/barcode/parse/",
            {"barcode": "[)>\x1e06\x1d1PLM7805CT\x1dQ5\x1e\x04"},
        )

        data = response.json()
        self.assertEqual((data["mpn"], data["quantity"]), ("LM7805CT", 5))

    def test_unknown_lcsc_part_can_be_imported(self):
        data = self.lookup(LCSC)

        self.assertNotIn("is_native", data)
        self.assertEqual(data["mpn"], "ST-1-102")
        self.assertEqual(data["barcode_data"]["quantity"], 2)

    def test_lcsc_part_is_found_by_its_sku(self):
        part = Part.objects.create(name="Fuse", description="Fuse")
        lcsc = Company.objects.create(name="LCSC", is_supplier=True)
        SupplierPart.objects.create(part=part, supplier=lcsc, SKU="C312270")

        data = self.lookup(LCSC)

        self.assertEqual(data["part_id"], part.pk)

    def test_inventree_json_code_is_no_label(self):
        data = self.lookup('{"foo": 1}')

        self.assertTrue(data["is_native"])
        self.assertEqual(data["mpn"], "")
