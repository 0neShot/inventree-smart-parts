"""A part that is moved gets the parameters of its new category."""

import json
from unittest import skipIf
from unittest.mock import patch

from common.models import Note, Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart
from part.models import Part, PartCategory, PartCategoryParameterTemplate

from inventree_smart_parts.api_clients.base import PartParameter
from inventree_smart_parts.services.part_creator import create_part_from_data

from .test_create import AuditLogEntry, CreateTestCase
from .test_import import found
from .test_supplier_import import ImportTestCase, hit

VALUES = (("Resistance", "10", "kΩ"), ("Tolerance", "1%"), ("Color", "red"))


def add_category(name, **templates):
    """Create a category with these parameters and their default values."""
    category = PartCategory.objects.create(name=name)
    for template, default in templates.items():
        PartCategoryParameterTemplate.objects.create(
            category=category,
            template=ParameterTemplate.objects.get_or_create(name=template)[0],
            default_value=default,
        )
    return category


def parameters(part):
    return {p.template.name: p.data for p in part.parameters_list.all()}


class MoveMixin:
    """The default category has no parameters, "Resistors" has three."""

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", True)
        self.plugin.set_setting("DEFAULT_CATEGORY", "Uncategorized")
        self.default = add_category("Uncategorized")
        self.resistors = add_category(
            "Resistors", Resistance="", Tolerance="5%", Mounting="SMD", Power=""
        )

    def save(self, part, **fields):
        """Change the part like a user, and let the worker run."""
        part = Part.objects.get(pk=part.pk)
        for name, value in fields.items():
            setattr(part, name, value)
        part.save()
        self.plugin.process_event("part_part.saved", id=part.pk)
        return part


class MoveTest(MoveMixin, CreateTestCase):
    def create_part(self, category=None):
        result = create_part_from_data(
            found("R1", *VALUES), category_id=(category or self.default).pk
        )
        return Part.objects.get(pk=result.part_id)

    def test_a_part_leaves_the_default_category(self):
        part = self.create_part()
        self.assertEqual(parameters(part), {})

        self.save(part, category=self.resistors)

        # The distributor's value wins over the default. Power is unknown.
        self.assertEqual(
            parameters(part),
            {"Resistance": "10 kΩ", "Tolerance": "1 %", "Mounting": "SMD"},
        )
        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        log = next(log for log in logs if log["message"] == "Parameters added: R1")
        self.assertIn("Mounting, Resistance, Tolerance", str(log))

    def test_existing_parameters_are_kept(self):
        part = self.create_part(self.resistors)
        self.set_value("Resistance", "12 kΩ")
        other = add_category("Special", Resistance="", Tolerance="", Color="")

        self.save(part, category=other)

        self.assertEqual(
            parameters(part),
            {"Resistance": "12 kΩ", "Tolerance": "1 %", "Color": "red"},
        )

    def set_value(self, name, value):
        Parameter.objects.filter(template__name=name).update(data=value)

    def move_from_the_wrong_category(self):
        """Move a part from "Resistors", where it also got the defaults."""
        part = self.create_part()
        self.save(part, category=self.resistors)
        self.set_value("Tolerance", "2 %")
        self.leds = add_category("LEDs", Color="", Mounting="THT")
        return self.save(part, category=self.leds)

    def test_parameters_of_the_wrong_category_are_removed(self):
        part = self.move_from_the_wrong_category()

        # The user changed the tolerance, so it stays
        self.assertEqual(
            parameters(part),
            {"Tolerance": "2 %", "Color": "red", "Mounting": "THT"},
        )
        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        log = next(log for log in logs if log["message"] == "Parameters removed: R1")
        self.assertIn("Resistance", str(log))
        self.assertNotIn("Tolerance", str(log))

    def test_removed_values_return_with_the_category(self):
        part = self.move_from_the_wrong_category()

        self.save(part, category=self.resistors)

        self.assertEqual(
            parameters(part),
            {"Resistance": "10 kΩ", "Tolerance": "2 %", "Mounting": "SMD"},
        )

    def test_parameters_from_the_user_are_kept(self):
        part = self.create_part(self.resistors)
        Parameter.objects.create(
            content_object=part,
            template=ParameterTemplate.objects.create(name="Shelf life"),
            data="2 years",
        )

        self.save(part, category=self.default)

        self.assertEqual(parameters(part), {"Shelf life": "2 years"})

    def test_without_the_limit_only_defaults_are_removed(self):
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", False)
        part = self.create_part()
        self.save(part, category=self.resistors)

        self.save(part, category=self.default)

        self.assertEqual(
            parameters(part),
            {"Resistance": "10 kΩ", "Tolerance": "1 %", "Color": "red"},
        )

    def test_a_deleted_parameter_does_not_come_back(self):
        part = self.create_part()
        self.save(part, category=self.resistors)
        part.parameters_list.filter(template__name="Tolerance").delete()

        self.save(part, description="Changed")

        self.assertNotIn("Tolerance", parameters(part))

    @skipIf(AuditLogEntry is None, "InvenTree has no history of parts")
    def test_the_user_who_moved_the_part_is_named(self):
        part = self.create_part()
        response = self.client.patch(
            f"/api/part/{part.pk}/",
            json.dumps({"category": self.resistors.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        # The worker has no current user
        self.plugin.process_event("part_part.saved", id=part.pk)

        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        log = next(log for log in logs if log["message"] == "Parameters added: R1")
        self.assertEqual(log["user"], str(self.user))
        self.assertEqual(
            part.parameters_list.get(template__name="Resistance").updated_by, self.user
        )

    def test_empty_parameters_are_filled_in(self):
        """InvenTree adds the parameters of the category without a value (#85)."""
        part = self.create_part(self.resistors)
        self.set_value("Resistance", "")
        other = add_category("Special", Resistance="", Color="")

        self.save(part, category=other)

        self.assertEqual(
            parameters(part),
            {"Resistance": "10 kΩ", "Color": "red"},
        )
        logs = self.client.get("/plugin/smartparts/api/logs/").json()["logs"]
        log = next(log for log in logs if log["message"] == "Parameters added: R1")
        self.assertIn("Color, Resistance", str(log))

    def test_empty_parameters_of_the_wrong_category_are_removed(self):
        part = self.create_part(self.resistors)
        self.set_value("Resistance", "")

        self.save(part, category=self.default)

        self.assertEqual(parameters(part), {})

    def test_no_default_for_a_value_that_must_be_unique(self):
        if not hasattr(ParameterTemplate, "unique"):
            self.skipTest("Needs a newer InvenTree")
        ParameterTemplate.objects.filter(name="Mounting").update(unique=10)
        part = self.create_part()

        self.save(part, category=self.resistors)

        self.assertNotIn("Mounting", parameters(part))

    def test_the_dashboard_sends_the_values_that_do_not_fit_yet(self):
        rows = [dict(zip(("name", "value", "unit"), row)) for row in VALUES]
        answer = self.create(
            "R2",
            category_id=self.default.pk,
            parameters=[],
            all_parameters=rows,
        )
        part = Part.objects.get(pk=answer["part_id"])

        self.save(part, category=self.resistors)

        self.assertEqual(parameters(part)["Resistance"], "10 kΩ")


class OlderPartTest(MoveMixin, CreateTestCase):
    """Parts from before the values were kept are looked up once."""

    def setUp(self):
        super().setUp()
        self.part = Part.objects.create(
            name="R1", description="Made up", category=self.default
        )
        company = Company.objects.create(name="TI", is_manufacturer=True)
        ManufacturerPart.objects.create(part=self.part, manufacturer=company, MPN="R1")
        self.answer = (found("R1", *VALUES), {}, [])
        search = patch(
            "inventree_smart_parts.services.part_search.find_part",
            side_effect=lambda *_: self.answer,
        )
        self.search = search.start()
        self.addCleanup(search.stop)

    def add_note(self):
        from django.contrib.contenttypes.models import ContentType

        Note.objects.create(
            model_type=ContentType.objects.get_for_model(Part),
            model_id=self.part.pk,
            title="SmartParts",
            content="Created with SmartParts",
        )

    def test_looked_up_once(self):
        self.add_note()
        self.save(self.part, description="Still in the default category")
        self.search.assert_not_called()

        self.save(self.part, category=self.resistors)
        self.assertEqual(parameters(self.part)["Resistance"], "10 kΩ")

        self.part.parameters_list.all().delete()
        self.save(self.part, description="Changed")
        self.assertEqual(self.search.call_count, 1)

    def test_tried_again_after_an_error(self):
        self.add_note()
        self.answer = (None, {"lcsc": "timeout"}, [])
        self.save(self.part, category=self.resistors)
        self.assertEqual(parameters(self.part), {})

        self.answer = (found("R1", *VALUES), {}, [])
        self.save(self.part)
        self.assertEqual(parameters(self.part)["Resistance"], "10 kΩ")

    def test_the_same_mpn_of_another_manufacturer(self):
        self.add_note()
        self.answer = (found("R1", *VALUES, manufacturer="Other"), {}, [])
        self.save(self.part, category=self.resistors)
        self.assertNotIn("Resistance", parameters(self.part))

    def test_parts_from_elsewhere_are_left_alone(self):
        self.save(self.part, category=self.resistors)
        self.search.assert_not_called()
        self.assertEqual(parameters(self.part), {})


class ImportDialogTest(MoveMixin, ImportTestCase):
    def test_values_that_were_not_picked_are_kept(self):
        self.hits = [
            hit(category="Odd > Thing", parameters=[PartParameter(*v) for v in VALUES])
        ]
        self.run_import(category_id=self.default.pk)
        part = Part.objects.get()
        self.assertEqual(parameters(part), {})

        self.save(part, category=self.resistors)

        self.assertEqual(parameters(part)["Resistance"], "10 kΩ")
