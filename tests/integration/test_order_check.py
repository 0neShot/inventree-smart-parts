"""Which parts of a BOM cannot be ordered yet, and how they are completed."""

import json
from unittest.mock import patch

from django.core.cache import cache

from company.models import Company, ManufacturerPart, SupplierPart
from part.models import BomItem, Part

from inventree_smart_parts.api_clients.base import PartData, PriceBreak
from inventree_smart_parts.services.order_check import same_manufacturer

from .base import SmartPartsTestCase

URL = "/plugin/smartparts/api/v1/"


class OrderCheckTestCase(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.user.is_superuser = True
        self.user.save()
        self.ti = Company.objects.create(name="Texas Instruments", is_manufacturer=True)
        self.mouser = Company.objects.create(name="Mouser", is_supplier=True)
        self.board = self.part("Board", assembly=True)

    def part(self, name, mpn=None, manufacturer=None, sku=None, **fields):
        part = Part.objects.create(name=name, description="Made up", **fields)
        if mpn:
            ManufacturerPart.objects.create(
                part=part, manufacturer=manufacturer or self.ti, MPN=mpn
            )
        if sku:
            SupplierPart.objects.create(part=part, supplier=self.mouser, SKU=sku)
        return part

    def use(self, part, assembly=None, **fields):
        BomItem.objects.create(
            part=assembly or self.board, sub_part=part, quantity=2, **fields
        )
        return part

    def check(self):
        response = self.client.get(f"{URL}bom-check/{self.board.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def reasons(self):
        return {row["name"]: row["reason"] for row in self.check()["missing_parts"]}

    def post(self, path, body=None):
        return self.client.post(
            URL + path, json.dumps(body or {}), content_type="application/json"
        )

    def find(self, part, results, **body):
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": "offline", **dict(enumerate(results))},
        ) as search:
            response = self.post(f"find-suppliers/{part.pk}/", body)
        self.assertEqual(response.status_code, 200, response.content)
        self.searches = search.call_count
        return response.json()


def offer(sku="595-LM358", mpn="LM358", source="mouser", **fields):
    return PartData(
        **{
            "mpn": mpn,
            "manufacturer": "Texas Instruments",
            "supplier_name": source.title(),
            "supplier_sku": sku,
            "supplier_url": f"https://example.com/{sku}",
            "source": source,
            "price_breaks": [PriceBreak(quantity=1, price=0.5, currency="EUR")],
            **fields,
        }
    )


class CheckTest(OrderCheckTestCase):
    def test_reasons(self):
        wurth = Company.objects.create(name="Würth", is_manufacturer=True)
        self.use(self.part("Ready", "A", sku="1"))
        self.use(self.part("Search", "LM358"), reference="U1")
        self.use(self.part("Coil", "7443", wurth))
        self.use(self.part("Own part"))
        self.use(self.part("Old", "B", active=False))
        self.use(self.part("Made here", "C", purchaseable=False))
        self.use(self.part("Software", virtual=True))
        paused = self.use(self.part("Paused", "D", sku="4"))
        SupplierPart.objects.filter(part=paused).update(active=False)
        self.post(f"direct-suppliers/{wurth.pk}/", {"enabled": False})
        wurth.refresh_from_db()
        wurth.metadata = {"smartparts": {"direct_supplier": True}}
        wurth.save()

        answer = self.check()

        self.assertEqual(
            {row["name"]: row["reason"] for row in answer["missing_parts"]},
            {
                "Search": "no_supplier_part",
                "Coil": "direct_supplier",
                "Own part": "no_mpn",
                "Old": "part_inactive",
                "Made here": "part_not_purchaseable",
                "Paused": "supplier_parts_inactive",
            },
        )
        self.assertEqual((answer["parts"], answer["missing"]), (7, 6))
        row = next(r for r in answer["missing_parts"] if r["name"] == "Search")
        self.assertEqual((row["mpns"], row["references"]), (["LM358"], ["U1"]))

        answer = self.post(f"bom-check/{self.board.pk}/").json()
        self.assertEqual((answer["created"], answer["missing"]), (1, 5))
        self.assertTrue(SupplierPart.objects.filter(SKU="7443").exists())

    def test_sub_assemblies_are_built_unless_they_can_be_bought(self):
        module = self.use(self.part("Module", assembly=True))
        bought = self.use(self.part("Bought module", assembly=True, sku="M1"))
        shared = self.use(self.part("Shared", "A"), module)
        self.use(shared)
        self.use(self.part("Not needed", "B"), bought)

        self.assertEqual(self.reasons(), {"Shared": "no_supplier_part"})

    def test_empty_assembly(self):
        module = self.use(self.part("Module", assembly=True))

        self.assertEqual(self.reasons(), {"Module": "empty_assembly"})
        self.assertNotEqual(module.pk, self.board.pk)


class FindTest(OrderCheckTestCase):
    def setUp(self):
        super().setUp()
        self.amplifier = self.use(self.part("Amplifier", "LM358"))

    def skus(self):
        return sorted(SupplierPart.objects.values_list("SKU", flat=True))

    def test_look_first_then_add(self):
        answer = self.find(self.amplifier, [offer()])
        self.assertEqual(answer["offers"][0]["sku"], "595-LM358")
        self.assertTrue(answer["offers"][0]["same_manufacturer"])
        self.assertEqual(answer["errors"], {"lcsc": "offline"})
        self.assertEqual(self.skus(), [])

        # Adding uses what was just found, not another request to the distributors
        answer = self.find(self.amplifier, [], add=True)
        self.assertEqual(self.searches, 0)
        self.assertEqual(answer["created"], 1)
        supplier_part = SupplierPart.objects.get(SKU="595-LM358")
        self.assertEqual(supplier_part.manufacturer_part.MPN, "LM358")
        self.assertEqual(supplier_part.pricebreaks.count(), 1)
        self.assertEqual(self.reasons(), {})

        self.assertEqual(self.find(self.amplifier, [offer()], add=True)["created"], 0)

    def test_only_real_order_numbers_of_the_same_part(self):
        answer = self.find(
            self.amplifier,
            [
                offer(""),
                offer("595-LM358P", mpn="LM358P"),
                offer("C7950", source="lcsc", mpn="LM358-TR"),
            ],
            add=True,
        )

        self.assertEqual(answer["created"], 1)
        self.assertEqual(self.skus(), ["C7950"])

    def test_another_manufacturer_needs_a_choice(self):
        other = offer("511-LM358", manufacturer="STMicroelectronics")

        answer = self.find(self.amplifier, [other], add=True)
        self.assertEqual((answer["created"], len(answer["offers"])), (0, 1))
        self.assertFalse(answer["offers"][0]["same_manufacturer"])

        response = self.post(
            f"find-suppliers/{self.amplifier.pk}/", {"add": True, "skus": ["LM358"]}
        )
        self.assertEqual(response.status_code, 400)  # not offered by anyone

        answer = self.find(self.amplifier, [other], add=True, skus=["511-LM358"])
        self.assertEqual(answer["created"], 1)

    def test_short_manufacturer_names(self):
        for name, other, expected in (
            ("TI", "Texas Instruments", True),
            ("STMicroelectronics", "ST", True),
            ("onsemi", "ON Semiconductor", True),
            ("Würth Elektronik", "WURTH ELEKTRONIK EISOS", True),
            ("Vishay / Dale", "VISHAY SEMICONDUCTOR DIODES DIVISION", True),
            ("Analog Devices Inc.", "Analog Devices / Maxim Integrated", True),
            ("Infineon / IR", "Infineon Technologies", True),
            ("Fairchild", "onsemi", True),
            ("ATMEL", "Microchip Technology", True),
            ("ST", "Texas Instruments", False),
            ("Shenzhen Sunlord", "Shenzhen Kinghelm", False),
            ("Taiwan Semiconductor", "Taiwan Memory", False),
            ("NXP", "Nexperia", False),
            ("", "Texas Instruments", False),
            ("Vishay", "", False),
        ):
            with self.subTest(name):
                self.assertEqual(same_manufacturer(name, other), expected)

    def test_part_without_an_mpn(self):
        response = self.post(f"find-suppliers/{self.part('Screw').pk}/")

        self.assertEqual(response.status_code, 400)

    def test_wrong_requests(self):
        url = f"find-suppliers/{self.amplifier.pk}/"
        for body in ({"add": "yes"}, {"add": True, "skus": "595"}):
            with self.subTest(body):
                self.assertEqual(self.post(url, body).status_code, 400)
        self.assertEqual(self.post("find-suppliers/999999/").status_code, 404)


class AccessTest(OrderCheckTestCase):
    def test_roles(self):
        part = self.use(self.part("Amplifier", "LM358"))
        self.user.is_superuser = False
        self.user.save()
        check = f"{URL}bom-check/{self.board.pk}/"

        self.assertEqual(self.client.get(check).status_code, 403)
        self.assignRole("purchase_order.view")
        self.assertEqual(self.client.get(check).status_code, 403)
        self.assignRole("part.view")
        self.assertEqual(self.client.get(check).status_code, 200)
        self.assertEqual(self.client.post(check).status_code, 403)
        self.assertEqual(self.post(f"find-suppliers/{part.pk}/").status_code, 403)

    def test_panel_only_for_assemblies(self):
        def panels(part):
            answer = self.client.get(
                "/api/plugins/ui/features/panel/",
                {"target_model": "part", "target_id": part.pk},
            )
            return [
                panel["key"]
                for panel in answer.json()
                if panel["plugin_name"] == "smartparts"
            ]

        self.assertIn("smartparts-order-check", panels(self.board))
        self.assertNotIn("smartparts-order-check", panels(self.part("Screw")))
