"""A BOM file is prepared by SmartParts and imported by InvenTree's own importer."""

import io
import json
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from importer.models import DataImportSession
from part.models import BomItem, Part

from inventree_smart_parts.services import bom_file

from .test_create import URL, CreateTestCase
from .test_import import add_part, found

ALTIUM = """Name,Description,Designator,Quantity,Manufacturer 1,Manufacturer Part Number 1
Board,Bare PCB,,1,,
100nF,Capacitor,"C1, C2",2,Murata,GRM155
Amplifier,Dual,U1,1,Texas Instruments,LM358
,Test point,TP1,1,,
Timer,555,U2,1,TI,NE555
"""


# As Altium writes it if the library has manufacturer and MPN in one field
COMBINED = """,Name,Description,Designator,Part Number,Qty
,79523141,Holder,BT1,Wurth Electronics 79523141,1
,C0805C106J8RACAUTO,Capacitor,C1,Yageo Group C0805C106J8RACAUTO,1
,BAT43WS-7-F,Diode,D8,Diodes Inc. BAT43WS-7-F,1
,TFCR0603-10W-E-1001FT-1K,Resistor,"R0, R1","Venkel TFCR0603-10W-E-1001FT-1K, ",2
,CD74HC4017M96,Counter,U2,Texas Instruments (TI) CD74HC4017M96,1
,3314G-1-104E,Trimmer,VR1,,1
"""


class ReadTest(CreateTestCase):
    def read(self, text, name="bom.csv", encoding="utf-8"):
        lines = bom_file.read(name, text.encode(encoding)).lines
        return [(item.mpn, item.amount, item.references) for item in lines]

    def test_altium(self):
        bom = bom_file.read("bom.csv", ALTIUM.encode())
        lines = bom.lines

        self.assertEqual(
            [(item.mpn, item.manufacturer, item.description) for item in lines],
            [
                ("GRM155", "Murata", "Capacitor"),
                ("LM358", "Texas Instruments", "Dual"),
                ("", "", "Test point"),
                ("NE555", "TI", "555"),
            ],
        )
        self.assertEqual(lines[0].references, ["C1", "C2"])
        self.assertEqual(bom.skipped, 1)  # the bare board

    def test_separators_and_encodings(self):
        text = "Designator;MPN;Description\nR1;ABC;10 kΩ ± 1 %\n"
        for encoding in ("utf-8-sig", "utf-16"):
            self.assertEqual(self.read(text, encoding=encoding), [("ABC", "1", ["R1"])])
        windows = "Designator\tMPN\tDescription\nR1\tABC\t±1 % größer\n"
        self.assertEqual(self.read(windows, encoding="cp1252"), [("ABC", "1", ["R1"])])

    def test_title_block_above_the_header(self):
        text = "Bill of Materials\nProject:,Board\n\nMPN,Quantity\nABC,3\n"
        self.assertEqual(self.read(text), [("ABC", "3", [])])

    def test_amounts(self):
        text = 'MPN,Quantity,Designator\nA,"2,50",\nB,10 cm,\nC,,"R1, R2"\nD,0,R3\n'
        self.assertEqual(
            [(mpn, amount) for mpn, amount, _ in self.read(text)],
            [("A", "2.5"), ("B", "10 cm"), ("C", "2"), ("D", "0")],
        )

    def test_the_same_part_twice_is_one_line(self):
        text = "MPN,Quantity,Designator\nA,1,R1\nB,1,R2\na,2,R3\n"
        self.assertEqual(
            self.read(text), [("A", "3", ["R1", "R3"]), ("B", "1", ["R2"])]
        )

    def test_excel(self):
        workbook = Workbook()
        workbook.active.append(["Designator", "Part Number", "Quantity"])
        workbook.active.append(["C1", "Murata GRM155", 1])
        file = io.BytesIO()
        workbook.save(file)

        lines = bom_file.read("bom.xlsx", file.getvalue()).lines
        self.assertEqual(
            (lines[0].mpn, lines[0].manufacturer, lines[0].amount),
            ("GRM155", "Murata", "1"),
        )

    def test_unusual_files(self):
        text = 'MPN,Quantity,Designator\nA,1,R1\nB,2,"R2, R3"\n'
        lines = [("A", "1", ["R1"]), ("B", "2", ["R2", "R3"])]
        for changed in (
            text.replace("\n", "\r"),  # older programs on a Mac
            text.replace("\n", "\r\n"),
            text.replace("A,", "A\0,"),
        ):
            with self.subTest(changed):
                self.assertEqual(self.read(changed), lines)

    def test_an_impossible_amount_is_kept_as_text(self):
        for amount in ("1E9999999", "1E900000", "1E-900000"):
            text = f"MPN,Quantity\nA,{amount}\nA,1\n"
            self.assertEqual(self.read(text), [("A", amount, []), ("A", "1", [])])

    def test_unusable_files_say_why(self):
        for name, content in (
            ("bom.csv", b"MPN,Quantity\n" + b"A" * 200_000 + b",1\n"),
            ("bom.pdf", b""),
            ("bom.xlsx", b"no excel"),
            ("bom.csv", b"only text\nand more\n"),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                bom_file.read(name, content)

    def parts(self, text, **options):
        lines = bom_file.read("bom.csv", text.encode(), **options).lines
        return [(item.mpn, item.manufacturer, bool(item.doubt)) for item in lines]

    def test_another_column_proves_the_mpn(self):
        self.assertEqual(
            self.parts(COMBINED),
            [
                ("79523141", "Wurth Electronics", False),
                ("C0805C106J8RACAUTO", "Yageo Group", False),
                ("BAT43WS-7-F", "Diodes Inc.", False),
                ("TFCR0603-10W-E-1001FT-1K", "Venkel", False),
                ("CD74HC4017M96", "Texas Instruments", False),
                ("3314G-1-104E", "", True),  # its part number is empty
            ],
        )

    def test_without_proof_the_line_is_in_doubt(self):
        text = "Part Number,Designator\n{},R1\n"
        for value, expected in (
            ("Venkel TFCR0603", ("TFCR0603", "Venkel", True)),
            ("Texas Instruments (TI) NE555", ("NE555", "Texas Instruments", True)),
            ("NE555", ("NE555", "", False)),
            ("43045 0412", ("43045 0412", "", False)),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.parts(text.format(value)), [expected])

    def test_choose_a_column(self):
        text = "Bestellnummer,Bauteil\nNE555,U1\n"
        bom = bom_file.read("bom.csv", text.encode())
        self.assertEqual((bom.headers, bom.lines), (["Bestellnummer", "Bauteil"], []))

        columns = {"mpn": "Bestellnummer", "references": "Bauteil"}
        bom = bom_file.read("bom.csv", text.encode(), columns)
        self.assertEqual((bom.lines[0].mpn, bom.lines[0].references), ("NE555", ["U1"]))
        with self.assertRaises(ValueError):
            bom_file.read("bom.csv", text.encode(), {"mpn": "Other"})

    def test_columns_with_the_same_name(self):
        text = "MPN,Designator,MPN\nA1,R1,B2\n"
        self.assertEqual(self.parts(text)[0][0], "A1")
        self.assertEqual(self.parts(text, columns={"mpn": "MPN (2)"})[0][0], "B2")

    def test_correct_a_line(self):
        edits = {"6": {"mpn": "3314G-1-104E", "manufacturer": "Bourns"}}
        self.assertEqual(
            self.parts(COMBINED, edits=edits)[-1], ("3314G-1-104E", "Bourns", False)
        )


class BomImportTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        self.board = Part.objects.create(
            name="Board", description="Made up", assembly=True
        )
        self.amplifier = add_part("Amplifier", "LM358", "Texas Instruments")
        client = patch("inventree_smart_parts.api_clients.LCSCClient")
        self.search = client.start().return_value
        self.search.search_by_mpn.side_effect = lambda mpn: found(mpn)
        self.search.search.side_effect = lambda mpn: [
            found(mpn, manufacturer="TI"),
            found(mpn, manufacturer="Murata Electronics"),
        ]
        self.addCleanup(client.stop)

    def send(self, action="check", text=ALTIUM, status=200, **options):
        response = self.client.post(
            f"{URL}api/v1/bom-import/{self.board.pk}/",
            {
                "action": action,
                "file": SimpleUploadedFile("bom.csv", text.encode()),
                **{name: json.dumps(value) for name, value in options.items()},
            },
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def rows(self, session_id):
        session = DataImportSession.objects.get(pk=session_id)
        return [
            (row.data.get("sub_part") or None, row.data["raw_amount"], row.valid)
            for row in session.rows.order_by("row_index")
        ]

    def test_check_changes_nothing(self):
        answer = self.send()

        self.assertEqual(
            [(row["mpn"], row["status"], row["part"]) for row in answer["rows"]],
            [
                ("GRM155", "missing", None),
                ("LM358", "found", self.amplifier.pk),
                ("", "no_mpn", None),
                ("NE555", "missing", None),
            ],
        )
        self.assertEqual(answer["skipped"], 1)
        self.assertEqual(Part.objects.count(), 2)
        self.assertEqual(DataImportSession.objects.count(), 0)

    def test_create_and_import(self):
        job = self.send("create")["job"]
        self.run_worker()
        self.assertEqual(self.job(job)["created"], 2)

        session = self.send("open")["session"]
        capacitor = Part.objects.get(name="GRM155")
        self.assertEqual(
            capacitor.manufacturer_parts.get().manufacturer.name, "Murata Electronics"
        )
        timer = Part.objects.get(name="NE555")
        # The test point has no part, so InvenTree asks for it
        self.assertEqual(
            self.rows(session),
            [
                (capacitor.pk, "2", True),
                (self.amplifier.pk, "1", True),
                (None, "1", False),
                (timer.pk, "1", True),
            ],
        )

        # What InvenTree does when the user accepts all valid rows
        rows = DataImportSession.objects.get(pk=session).rows.filter(valid=True)
        response = self.client.post(
            f"/api/importer/session/{session}/accept_rows/",
            json.dumps({"rows": [row.pk for row in rows]}),
            content_type="application/json",
        )
        self.assertLess(response.status_code, 300, response.content)
        item = BomItem.objects.get(sub_part=capacitor)
        self.assertEqual(
            (item.part, item.quantity, item.reference, item.note),
            (self.board, 2, "C1, C2", ""),
        )
        self.assertEqual(BomItem.objects.count(), 3)

        # The same file again adds nothing
        again = self.send()
        self.assertEqual(
            [row["in_bom"] for row in again["rows"]], ["same", "same", "", "same"]
        )
        self.assertEqual(self.rows(self.send("open")["session"]), [(None, "1", False)])

    def test_a_line_without_a_part_says_what_is_wanted(self):
        session = DataImportSession.objects.get(pk=self.send("open")["session"])
        row = session.rows.order_by("row_index").first()

        self.assertEqual(row.data["note"], "GRM155, Murata, Capacitor")
        self.assertIn("sub_part", row.errors)
        self.assertEqual(session.user, self.user)

    def test_the_manufacturer_decides_between_parts_with_the_same_mpn(self):
        other = add_part("Other amplifier", "LM358", "Diodes")
        text = "MPN,Manufacturer,Quantity\nLM358,{},1\n"

        def check(manufacturer):
            row = self.send(text=text.format(manufacturer))["rows"][0]
            return row["status"], row["part"], row["other_manufacturer"]

        self.assertEqual(check("TI"), ("found", self.amplifier.pk, ""))
        self.assertEqual(check("Diodes Incorporated"), ("found", other.pk, ""))
        self.assertEqual(check(""), ("ambiguous", None, ""))
        other.manufacturer_parts.all().delete()
        self.assertEqual(
            check("onsemi"), ("found", self.amplifier.pk, "Texas Instruments")
        )

    def test_the_mpn_of_another_manufacturer_can_be_a_separate_part(self):
        text = "MPN,Manufacturer,Quantity\nLM358,onsemi,1\nLM358,ST,1\n"

        def check():
            edits = {"1": {"separate_part": "yes"}}
            rows = self.send(text=text, edits=edits)["rows"]
            return [(row["status"], row["other_manufacturer"]) for row in rows]

        name = "Texas Instruments"
        self.assertEqual(check(), [("missing", ""), ("found", name)])
        with patch("inventree_smart_parts.batch.jobs.start", return_value="1") as start:
            edits = {"1": {"separate_part": "yes"}, "2": {"separate_part": "yes"}}
            self.send("create", text=text, edits=edits)
        self.assertEqual(
            [(r["manufacturer"], r["separate_part"]) for r in start.call_args[0][0]],
            [("onsemi", True), ("ST", True)],
        )

        # Several parts have the MPN, but none is from the manufacturer of the file
        add_part("Other amplifier", "LM358", "Diodes")
        self.assertEqual(
            check(), [("missing", ""), ("ambiguous", "Diodes, Texas Instruments")]
        )
        wanted = add_part("Third amplifier", "LM358", "onsemi")
        rows = self.send(text=text, edits=edits)["rows"]
        self.assertEqual((rows[0]["status"], rows[0]["part"]), ("found", wanted.pk))

    def test_text_instead_of_a_file(self):
        response = self.post(
            f"api/v1/bom-import/{self.board.pk}/", {"text": "MPN,Quantity\nLM358,1\n"}
        )
        self.assertEqual(response.json()["rows"][0]["part"], self.amplifier.pk)
        for body in ({}, {"text": "Comment\n1\n"}):
            answer = self.post(f"api/v1/bom-import/{self.board.pk}/", body)
            self.assertEqual(answer.status_code, 400)

    def add_item(self, part, quantity, reference):
        return BomItem.objects.create(
            part=self.board, sub_part=part, quantity=quantity, reference=reference
        )

    def accept(self, session_id):
        session = DataImportSession.objects.get(pk=session_id)
        rows = [row.pk for row in session.rows.filter(valid=True)]
        response = self.client.post(
            f"/api/importer/session/{session_id}/accept_rows/",
            json.dumps({"rows": rows}),
            content_type="application/json",
        )
        self.assertLess(response.status_code, 300, response.content)

    def test_a_changed_line_is_updated(self):
        item = self.add_item(self.amplifier, 1, "U1")
        BomItem.objects.filter(pk=item.pk).update(note="Keep me", optional=True)
        text = 'MPN,Designator,Quantity\nLM358,"U1, U2",2\n'

        row = self.send(text=text)["rows"][0]
        self.assertEqual((row["in_bom"], row["bom_reference"]), ("changed", "U1"))
        self.send("open", text, status=400)  # nothing is new
        self.accept(self.send("update", text)["session"])

        item = BomItem.objects.get()
        self.assertEqual(
            (item.quantity, item.reference, item.note, item.optional),
            (2, "U1, U2", "Keep me", True),
        )
        self.assertEqual(self.send(text=text)["rows"][0]["in_bom"], "same")
        self.send("update", text, status=400)

    def test_a_file_without_designators_keeps_them(self):
        self.add_item(self.amplifier, 1, "U1")
        text = "MPN,Quantity\nLM358,{}\n"
        self.assertEqual(self.send(text=text.format(1))["rows"][0]["in_bom"], "same")
        self.accept(self.send("update", text.format(3))["session"])
        self.assertEqual(BomItem.objects.get().reference, "U1")

    def test_a_part_that_is_in_the_bom_several_times(self):
        self.add_item(self.amplifier, 1, "U1")
        self.add_item(self.amplifier, 1, "U2")
        text = 'MPN,Designator,Quantity\nLM358,"{}",2\n'
        for references, expected in (("U1, U2", "same"), ("U1, U3", "several")):
            row = self.send(text=text.format(references))["rows"][0]
            self.assertEqual(row["in_bom"], expected)
            self.send("open", text.format(references), status=400)
            self.send("update", text.format(references), status=400)

    def test_two_spellings_of_a_manufacturer_are_one_line(self):
        text = (
            "MPN,Manufacturer,Designator,Quantity\n"
            "LM358,TI,U1,1\nLM358,Texas Instruments,U2,1\n"
        )
        self.assertEqual(
            self.rows(self.send("open", text)["session"]),
            [(self.amplifier.pk, "2", True)],
        )

    def test_a_part_picked_by_hand_is_known_again(self):
        self.add_item(self.amplifier, 1, "TP1")
        answer = self.send(text="MPN,Designator,Quantity\n,TP1,1\n,TP2,1\n")
        self.assertEqual(
            [(row["part"], row["in_bom"]) for row in answer["rows"]],
            [(self.amplifier.pk, "same"), (None, "")],
        )

    def test_parts_that_are_not_in_the_file_are_named(self):
        self.add_item(self.amplifier, 1, "U9")
        answer = self.send(text="MPN,Quantity\nNE555,1\n")
        self.assertEqual(
            [(item["part"], item["reference"]) for item in answer["not_in_file"]],
            [(self.amplifier.pk, "U9")],
        )

    def test_corrections_reach_the_created_part(self):
        text = "Value,Designator\nwrong,U1\n"
        options = {
            "columns": {"mpn": "Value"},
            "edits": {"1": {"mpn": "NE555", "manufacturer": ""}},
        }
        self.assertEqual(self.send(text=text)["rows"][0]["status"], "no_mpn")
        self.send("create", text, **options)
        self.run_worker()
        self.assertTrue(Part.objects.filter(name="NE555").exists())
        self.assertFalse(Part.objects.filter(name="wrong").exists())

    def test_bad_options(self):
        self.send(status=400, columns={"mpn": "Unknown"})
        self.send(status=400, columns=["mpn"])
        self.send(status=400, edits={"1": "NE555"})

    def test_a_distributor_without_keys_is_not_an_error(self):
        self.plugin.set_setting("TME_ENABLED", True)
        self.search.search_by_mpn.side_effect = lambda mpn: None
        self.search.search.side_effect = lambda mpn: []
        job = self.send("create")["job"]
        self.run_worker()
        errors = self.job(job)["errors"]
        self.assertEqual(
            {item["error"] for item in errors}, {"No results from any distributor"}
        )

    def test_nothing_to_create(self):
        self.send("create", "MPN,Quantity\nLM358,1\n", status=400)

    def test_roles(self):
        self.user.is_superuser = False
        self.user.save()
        self.send(status=403)

    def test_only_assemblies(self):
        self.board = self.amplifier
        self.send(status=404)
