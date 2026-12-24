"""A language model checks and corrects the category mapping."""

from unittest.mock import patch

from django.utils.module_loading import import_string

from part.models import Part, PartCategory

from .test_category_parameters import add_category, parameters
from .test_import import add_part
from .test_mcp import McpTestCase

NAME = "Passives > Thingamabobs"


class CategoryTest(McpTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting("LIMIT_PARAMETERS_TO_CATEGORY", True)
        self.plugin.set_setting("DEFAULT_CATEGORY", "Uncategorized")
        self.default = add_category("Uncategorized")
        self.wanted = add_category("Gadgets", Channels="")

    def add(self, mpn, category=None, name=NAME):
        """Import a part into a category through MCP."""
        self.offers = [self.offer(mpn, category=name)]
        category = category or self.default
        shown = self.call("find_part", mpn=mpn, category_id=category.pk)
        answer = self.call(
            "import_part",
            mpn=mpn,
            manufacturer="TI",
            category_id=category.pk,
            code=shown["code"],
        )
        return Part.objects.get(pk=answer["part"])

    def check(self, user=None, **options):
        rows = self.call("check_categories", user, **options)["mappings"]
        return {row["distributor_category"]: row for row in rows}

    def test_correct_a_category(self):
        first, second = self.add("X1"), self.add("X2")
        row = self.check()[NAME]
        self.assertIsNone(row["mapped_to"])
        self.assertEqual((row["parts"], row["parts_elsewhere"]), (2, 2))
        self.assertEqual(row["examples"][0]["category"], "Uncategorized")

        self.call(
            "correct_category",
            distributor_category=NAME,
            category_id=self.wanted.pk,
            part_ids=[first.pk],
        )
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.category, self.wanted)
        self.assertEqual(parameters(first), {"Channels": "2"})
        self.assertEqual(second.category, self.default)  # not named

        row = self.check()[NAME]
        self.assertEqual(row["mapped_to"]["path"], "Gadgets")
        self.assertTrue(row["learned"])
        self.assertEqual([part["id"] for part in row["examples"]], [second.pk])

        self.offers = [self.offer("X3", category=NAME)]
        category = self.call("find_part", mpn="X3")["category"]
        self.assertEqual((category["id"], category["certain"]), (self.wanted.pk, True))
        self.assertIn(
            ("testuser", "MCP", f"Category corrected: {NAME}"), self.entries()
        )

    def test_changes_by_others_meanwhile(self):
        first, second, third = (self.add(mpn) for mpn in ("X1", "X2", "X3"))
        path = "inventree_smart_parts.services.category_parameters.fill_after_move"
        fill = import_string(path)

        def meanwhile(plugin, part_id):
            fill(plugin, part_id)
            if part_id == first.pk:
                Part.objects.filter(pk=second.pk).update(description="By Grace")
                Part.objects.filter(pk=third.pk).update(metadata={})

        with patch(path, meanwhile):
            answer = self.call(
                "correct_category",
                distributor_category=NAME,
                category_id=self.wanted.pk,
                part_ids=[first.pk, second.pk, third.pk],
            )
        self.assertEqual(answer["moved"], [first.pk, second.pk])
        self.assertEqual(list(answer["not_moved"]), [str(third.pk)])
        second.refresh_from_db()
        third.refresh_from_db()
        self.assertEqual(second.description, "By Grace")
        self.assertEqual(second.category, self.wanted)
        self.assertEqual(third.category, self.default)

    def test_what_is_listed(self):
        self.add("X1", self.category, name="Amplifiers")
        self.assertEqual(self.check(), {})
        self.assertIn("Amplifiers", self.check(show_all=True))

        self.add("X2", self.wanted, name="Amplifiers")
        answer = self.call("check_categories")
        self.assertEqual([row["parts_elsewhere"] for row in answer["mappings"]], [1])
        self.assertEqual(answer["parameters"], {"Amplifiers": []})

    def test_refused_corrections(self):
        other = add_part("NE555")
        group = PartCategory.objects.create(name="Group", structural=True)
        good = {"distributor_category": NAME, "category_id": self.wanted.pk}
        self.assertIn(
            "Not imported from",
            self.refused("correct_category", **good, part_ids=[other.pk]),
        )
        self.refused("correct_category", **{**good, "category_id": group.pk})
        self.assertEqual(self.check(show_all=True), {})

    def test_roles(self):
        part = self.add("X1")
        grace = self.other_user("part.view", "part_category.view")
        good = {"distributor_category": NAME, "category_id": self.wanted.pk}
        self.assertIn(NAME, self.check(grace))
        self.refused("correct_category", grace, **good)
        self.assignRole("part_category.change")
        self.refused("correct_category", grace, **good, part_ids=[part.pk])
        self.call("correct_category", grace, **good)
        part.refresh_from_db()
        self.assertEqual(part.category, self.default)
