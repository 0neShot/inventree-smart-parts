"""A BOM that a language model imports through inventree-mcp."""

from part.models import BomItem, Part

from .test_bom_import import ALTIUM
from .test_import import add_part
from .test_mcp import McpTestCase


class BomTest(McpTestCase):
    def setUp(self):
        super().setUp()
        self.board = Part.objects.create(
            name="Board", description="Made up", assembly=True
        )
        self.amplifier = add_part("Amplifier", "LM358", "Texas Instruments")
        self.offers = [
            self.offer("GRM155", manufacturer="Murata"),
            self.offer("NE555"),
        ]

    def read(self, text=ALTIUM, user=None, **options):
        return self.call(
            "read_bom", user, assembly_id=self.board.pk, text=text, **options
        )

    def lines(self):
        return {
            item.sub_part.name: (float(item.quantity), item.reference)
            for item in BomItem.objects.filter(part=self.board)
        }

    def test_import(self):
        self.server.set_setting("MCP_READ_ONLY", True)
        bom = self.read()
        self.server.set_setting("MCP_READ_ONLY", False)
        self.assertEqual(
            [(row["mpn"], row["status"], row["clear"]) for row in bom["rows"]],
            [
                ("GRM155", "missing", True),
                ("LM358", "found", True),
                ("", "no_mpn", False),
                ("NE555", "missing", True),
            ],
        )
        self.assertEqual((Part.objects.count(), self.lines()), (2, {}))

        job = self.call("create_bom_parts", bom_id=bom["bom_id"])["job"]
        self.run_worker()
        status = self.call("get_job", job_id=int(job))
        self.assertEqual((status["status"], status["created"]), ("completed", 2))

        answer = self.call("write_bom", bom_id=bom["bom_id"])
        self.assertEqual(answer["written"], 3)
        self.assertEqual([row["references"] for row in answer["left"]], [["TP1"]])
        self.assertEqual(
            self.lines(),
            {"GRM155": (2, "C1, C2"), "Amplifier": (1, "U1"), "NE555": (1, "U2")},
        )
        self.assertIn(
            "Nothing to import", self.refused("write_bom", bom_id=bom["bom_id"])
        )
        self.assertEqual(len(self.lines()), 3)

        self.assertIn(("testuser", "MCP", "BOM lines added: Board"), self.entries())

    def test_a_changed_line_is_only_updated_if_asked(self):
        BomItem.objects.create(
            part=self.board, sub_part=self.amplifier, quantity=1, reference="U1"
        )
        bom = self.read('MPN,Designator,Quantity\nLM358,"U1, U2",2\n')
        self.refused("write_bom", bom_id=bom["bom_id"])
        self.assertEqual(self.lines(), {"Amplifier": (1, "U1")})

        answer = self.call("write_bom", bom_id=bom["bom_id"], update=True)
        self.assertEqual(answer, {"written": 1, "left": []})
        self.assertEqual(self.lines(), {"Amplifier": (2, "U1, U2")})

    def test_a_line_in_doubt_is_not_used_until_it_is_corrected(self):
        text = "Part Number,Designator\nVenkel NE555,U1\n"
        bom = self.read(text)
        self.assertFalse(bom["rows"][0]["clear"])
        self.assertIn(
            "No parts are missing",
            self.refused("create_bom_parts", bom_id=bom["bom_id"]),
        )

        row = str(bom["rows"][0]["rows"][0])
        fixed = self.read(
            "", bom_id=bom["bom_id"], edits={row: {"mpn": "LM358", "manufacturer": ""}}
        )
        self.assertTrue(fixed["rows"][0]["clear"])
        self.call("write_bom", bom_id=fixed["bom_id"])
        self.assertEqual(self.lines(), {"Amplifier": (1, "U1")})

    def test_a_part_of_another_manufacturer_is_not_used(self):
        bom = self.read("MPN,Manufacturer,Designator\nLM358,Venkel,U1\n")
        self.assertEqual(bom["rows"][0]["other_manufacturer"], "Texas Instruments")
        self.refused("write_bom", bom_id=bom["bom_id"])
        self.assertEqual(self.lines(), {})

    def test_only_who_has_read_the_bom_may_write_it(self):
        bom = self.read()
        grace = self.other_user("part.view", "bom.view")
        self.refused("write_bom", grace, bom_id=bom["bom_id"])
        own = self.read(user=grace)
        self.refused("write_bom", grace, bom_id=own["bom_id"])  # no role for it
        self.assignRole("bom.add")
        self.refused("create_bom_parts", grace, bom_id=own["bom_id"])
        self.refused("write_bom", grace, bom_id=bom["bom_id"])
        self.call("write_bom", grace, bom_id=own["bom_id"])
        self.assertEqual(self.lines(), {"Amplifier": (1, "U1")})

    def test_a_text_that_is_no_bom(self):
        message = self.refused("read_bom", assembly_id=self.board.pk, text="only text")
        self.assertIn("The file has no table", message)
