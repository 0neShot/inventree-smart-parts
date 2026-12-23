"""What an import does to the parts that are already in InvenTree."""

import json
from dataclasses import replace
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType

from common.models import Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart
from part.models import Part, PartCategory
from plugin import registry

from inventree_smart_parts.api_clients.base import PartData, PartParameter
from inventree_smart_parts.services.duplicate_checker import check_duplicate
from inventree_smart_parts.services.part_creator import create_part_from_data

from .base import SmartPartsTestCase

URL = "/plugin/smartparts/"


def found(mpn="LM358", *parameters, manufacturer="TI"):
    return PartData(
        mpn=mpn,
        manufacturer=manufacturer,
        description="Made up",
        source="lcsc",
        parameters=[PartParameter(*parameter) for parameter in parameters],
    )


def add_part(name, mpn=None, manufacturer="TI"):
    part = Part.objects.create(name=name, description="Made up")
    if mpn:
        company, _ = Company.objects.get_or_create(
            name=manufacturer, defaults={"is_manufacturer": True}
        )
        ManufacturerPart.objects.create(part=part, manufacturer=company, MPN=mpn)
    return part


def parameter(part, name):
    return Parameter.objects.get(
        model_type=ContentType.objects.get_for_model(Part),
        model_id=part.pk,
        template__name=name,
    )


def set_parameter(part, name, units, data):
    template = ParameterTemplate.objects.create(name=name, units=units)
    Parameter.objects.create(
        model_type=ContentType.objects.get_for_model(Part),
        model_id=part.pk,
        template=template,
        data=data,
    )


class ParameterTest(SmartPartsTestCase):
    def test_units_are_kept(self):
        ParameterTemplate.objects.create(name="Capacitance", units="F")
        result = create_part_from_data(
            found("C1", ("Capacitance", "100", "nF"), ("Resistance", "4k7"))
        )
        part = Part.objects.get(pk=result.part_id)

        self.assertEqual(parameter(part, "Capacitance").data, "100 nF")
        self.assertAlmostEqual(parameter(part, "Capacitance").data_numeric, 1e-7)

        # The first part made the template in kΩ, the second is in Ω
        result = create_part_from_data(found("R2", ("Resistance", "470", "Ω")))
        part = Part.objects.get(pk=result.part_id)
        self.assertAlmostEqual(parameter(part, "Resistance").data_numeric, 0.47)

    def test_update_keeps_existing_values(self):
        part = add_part("LM358", "LM358")
        set_parameter(part, "Voltage", "V", "5")

        create_part_from_data(
            found("LM358", ("Voltage", "32", "V"), ("Channels", "2")),
            update_existing=True,
            existing_part_id=part.pk,
        )

        self.assertEqual(parameter(part, "Voltage").data, "5")
        self.assertEqual(parameter(part, "Channels").data, "2")

    def test_editor_saves_what_the_user_reviewed(self):
        part = add_part("LM358", "LM358")
        set_parameter(part, "Voltage", "V", "5")
        set_parameter(part, "Current", "A", "0.02")
        set_parameter(part, "Tolerance", "%", "±1%")
        self.user.is_superuser = True
        self.user.save()

        shown = self.client.get(f"{URL}api/part/{part.pk}/").json()["parameters"]
        self.assertIn({"name": "Current", "value": "20", "unit": "mA"}, shown)
        self.assertIn({"name": "Tolerance", "value": "±1%", "unit": ""}, shown)

        for row in shown:
            if row["name"] == "Voltage":
                row["value"] = "32"
        response = self.client.post(
            f"{URL}create/",
            json.dumps(
                {
                    "mpn": "LM358",
                    "update_existing": True,
                    "existing_part_id": part.pk,
                    "parameters": shown,
                }
            ),
            content_type="application/json",
        )

        self.assertTrue(response.json()["success"], response.content)
        self.assertEqual(parameter(part, "Voltage").data, "32")
        # The same quantity is not written again in another form
        self.assertEqual(parameter(part, "Current").data, "0.02")


class DuplicateTest(SmartPartsTestCase):
    def test_what_is_a_duplicate(self):
        part = add_part("Amplifier", "LM358DR")
        reel = add_part("Regulator", "LT1763CS8#PBF")
        named = add_part("NE555P")

        for mpn, expected in {
            "LM358DR": part,
            "lm358dr": part,
            "LM358DR-TR": part,
            "LT1763CS8": reel,
            "LT1763CS8-TR": reel,
            "NE555P": named,
            "LM358-TR": None,  # another package
            "LM358": None,
            "LM358DR-1": None,
        }.items():
            with self.subTest(mpn):
                result = check_duplicate(mpn)
                self.assertEqual(
                    result.existing_part_id, expected.pk if expected else None
                )

    def test_manufacturer_is_preferred(self):
        add_part("Amplifier", "LM358", "ST")
        wanted = add_part("Amplifier TI", "LM358", "TI")

        self.assertEqual(check_duplicate("LM358", "TI").existing_part_id, wanted.pk)

    def test_failed_check_is_not_no_duplicate(self):
        with (
            patch(
                "company.models.ManufacturerPart.objects.select_related",
                side_effect=RuntimeError,
            ),
            self.assertRaises(RuntimeError),
        ):
            check_duplicate("LM358")


class ImportTest(SmartPartsTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.plugin = registry.get_plugin("smartparts")
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", False)
        for source in ("MOUSER", "DIGIKEY", "ELEMENT14", "TME"):
            self.plugin.set_setting(f"{source}_ENABLED", False)
        self.plugin.set_setting("LCSC_ENABLED", True)
        PartCategory.objects.create(name="Amplifiers")

    def api_import(self, **body):
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found()},
        ):
            return self.client.post(
                f"{URL}api/v1/import/",
                json.dumps({"mpn": "LM358", "auto_create": True, **body}),
                content_type="application/json",
            ).json()

    def test_api_creates_a_part_only_once(self):
        for action in ("ask", "skip"):
            self.plugin.set_setting("DUPLICATE_ACTION", action)
            first = self.api_import()
            second = self.api_import()

            self.assertEqual(second["action"], "skipped")
            self.assertFalse(second["created"])
            self.assertEqual(second["part_id"], first["part_id"])
        self.assertEqual(self.api_import(update_existing=False)["action"], "skipped")
        self.assertEqual(self.api_import(update_existing=True)["action"], "updated")
        self.assertEqual(Part.objects.filter(name="LM358").count(), 1)

    def test_batch_checks_the_mpn_that_was_found(self):
        from inventree_smart_parts.batch.importer import _process_single_row

        self.plugin.set_setting("DUPLICATE_ACTION", "ask")
        part = add_part("Amplifier", "LM358")

        with patch("inventree_smart_parts.api_clients.LCSCClient") as client:
            part_data = replace(found(), supplier_sku="C7950")
            client.return_value.search_by_mpn.return_value = part_data
            row = _process_single_row({"mpn": "C7950"}, 1, self.plugin)

        self.assertEqual((row.status, row.part_id), ("duplicate", part.pk))

    def test_another_part_is_not_merged(self):
        other = found("LM358P")
        other.source = "mouser"
        with patch(
            "inventree_smart_parts.services.part_search.search_sources",
            return_value={"lcsc": found("LM358"), "mouser": other},
        ):
            answer = self.client.post(
                f"{URL}api/v1/import/",
                json.dumps({"mpn": "LM358"}),
                content_type="application/json",
            ).json()

        self.assertEqual(answer["sources_found"], ["lcsc"])
