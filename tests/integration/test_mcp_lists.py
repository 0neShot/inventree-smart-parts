"""The tools for language models that read and change the mapping lists."""

from inventree_smart_parts.services import mapping_store
from part.models import PartCategory

from .test_mcp import McpTestCase


class MappingListToolTest(McpTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        mapping_store.save("CATEGORY_SYNONYMS", {"Bead": "Ferrite"})
        mapping_store.save("TRACKED_UNKNOWN_PARAMETERS", {"Height": 3, "Reach": 1})

    def change(self, list_name, name, **options):
        return self.call(
            "change_mapping_list", list_name=list_name, name=name, **options
        )["entry"]

    def names(self, list_name):
        answer = self.call("get_mapping_list", list_name=list_name)
        return [entry["name"] for entry in answer[list_name]]

    def test_each_list_is_shown_alone(self):
        shown = {
            "categories": ["categories", "category_choices"],
            "synonyms": ["synonyms"],
            "parameters": ["parameter_choices", "parameters"],
            "unknown_parameters": ["parameter_choices", "unknown_parameters"],
        }
        for name, keys in shown.items():
            with self.subTest(name):
                answer = self.call("get_mapping_list", list_name=name)
                self.assertEqual(sorted(answer), keys)
        self.refused("get_mapping_list", list_name="settings")

    def test_add_change_and_remove(self):
        self.assertEqual(self.change("synonyms", "MLCC", value="Chip")["value"], "Chip")
        entry = self.change("synonyms", "MLCC", value="Ceramic")
        self.assertEqual(entry["value"], "Ceramic")
        self.assertEqual(self.names("synonyms"), ["Bead", "MLCC"])

        self.assertIsNone(self.change("synonyms", "Bead", remove=True))
        self.assertEqual(self.names("synonyms"), ["MLCC"])
        self.assertIn(
            ("testuser", "MCP", "Mapping list changed: synonyms"), self.entries()
        )

    def test_unknown_parameters_are_sorted_out(self):
        self.assertTrue(self.change("parameters", "Reach", ignored=True)["ignored"])
        self.change("parameters", "Height", value="Package height")
        self.assertEqual(self.names("unknown_parameters"), [])
        self.assertEqual(self.names("parameters"), ["Height", "Reach"])

    def test_wrong_changes_are_refused(self):
        PartCategory.objects.create(name="Passive", structural=True)
        for list_name, name, options in (
            ("categories", "Chip Resistor", {"value": "Passive"}),
            ("categories", "Chip Resistor", {"value": "Nowhere"}),
            ("synonyms", "Bed", {"remove": True}),
            ("synonyms", "MLCC", {}),
            ("unknown_parameters", "Height", {"value": "Height"}),
        ):
            with self.subTest(name, **options):
                self.refused(
                    "change_mapping_list", list_name=list_name, name=name, **options
                )
        self.assertEqual(self.names("synonyms"), ["Bead"])
        self.assertEqual(self.names("categories"), [])

    def test_only_for_administrators(self):
        grace = self.other_user("part_category.change", "part.change")
        self.refused("get_mapping_list", grace, list_name="synonyms")
        change = {"list_name": "synonyms", "name": "Bead", "remove": True}
        self.refused("change_mapping_list", grace, **change)
        self.assertEqual(self.names("synonyms"), ["Bead"])
