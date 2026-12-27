"""Values that SmartParts 1.2.0 saved without their unit are found, not changed."""

import csv
import io
import json
from dataclasses import replace
from unittest.mock import patch

from django.contrib.auth import get_user_model

from common.models import DataOutput, Parameter

from inventree_smart_parts.services import value_check

from .test_create import CreateTestCase
from .test_import import add_part, found, parameter, set_parameter
from .test_mcp import McpTestCase

API = "/plugin/smartparts/api/v1/value-check/"
MODULE = "inventree_smart_parts.services.value_check"


class ValueCheckTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        client = patch("inventree_smart_parts.api_clients.LCSCClient").start()
        self.addCleanup(patch.stopall)
        self.search = client.return_value.search_by_mpn
        # The same answer, whether the manufacturer is known or not
        client.return_value.search.side_effect = lambda mpn: [
            hit for hit in [self.search(mpn)] if hit
        ]

    def add(self, mpn, data, name="Capacitance", units="uF"):
        part = add_part(mpn, mpn)
        set_parameter(part, name, units, data)
        return part

    def start(self, **data):
        answer = self.client.post(API, json.dumps(data), "application/json")
        self.assertEqual(answer.status_code, 200, answer.content)
        return answer.json()

    def result(self, job):
        return self.client.get(f"{API}{job}/").json()

    def check(self, **data):
        job = self.start(**data)["job"]
        self.run_worker()
        return self.result(job)

    def user_with(self, role):
        user = get_user_model().objects.create_user("grace", password="made-up")
        user.groups.add(self.group)
        self.assignRole(role)
        return user

    def test_lost_unit(self):
        part = self.add("C1", "100")
        self.search.side_effect = lambda mpn: found(mpn, ("Capacitance", "100", "nF"))
        job = self.start()
        self.assertEqual(job["parts"], 1)
        self.assertFalse(self.result(job["job"])["complete"])
        self.run_worker()

        answer = self.result(job["job"])
        self.assertTrue(answer["complete"])
        self.assertEqual(
            answer["wrong"],
            [
                {
                    "part": part.pk,
                    "name": "C1",
                    "parameter": "Capacitance",
                    "saved": "100 uF",
                    "distributor": "100 nF",
                }
            ],
        )
        self.assertEqual(answer["unchecked"], [])
        self.assertEqual(parameter(part, "Capacitance").data, "100")

        file = self.client.get(f"{API}{job['job']}/?csv=true").content.decode()
        rows = list(csv.DictReader(io.StringIO(file.lstrip("\ufeff"))))
        self.assertEqual((rows[0]["name"], rows[0]["distributor"]), ("C1", "100 nF"))

    def test_a_name_is_no_formula_in_a_spreadsheet(self):
        self.assertEqual(
            [
                value_check.for_spreadsheet(text)
                for text in ("=1+1", "@SUM(A1)", "+A1", "-40 °C", "+5V", "100 nF", 7)
            ],
            ["'=1+1", "'@SUM(A1)", "'+A1", "-40 °C", "+5V", "100 nF", 7],
        )

    def test_right_and_changed_values(self):
        self.add("C1", "100")
        self.add("C2", "100 nF", "Kept")
        self.add("R1", "125", "Temperature", "degC")
        self.add("V1", "5", "Voltage", "V")
        offers = {
            "C1": ("Capacitance", "100", "µF"),
            "R1": ("Temperature", "125", "°C"),
            "V1": ("Voltage", "32", "V"),  # another number was entered by someone
        }
        self.search.side_effect = lambda mpn: found(mpn, offers[mpn])
        answer = self.check()
        self.assertEqual((answer["parts"], answer["checked"]), (3, 3))
        self.assertEqual((answer["wrong"], answer["unchecked"]), ([], []))

    def test_manufacturer_decides_if_several_have_the_mpn(self):
        self.add("C1", "100")
        name = found("C1").manufacturer
        self.plugin.set_setting("TME_ENABLED", True)
        self.plugin.set_setting("TME_API_TOKEN", "token")
        self.plugin.set_setting("TME_API_SECRET", "secret")
        other = replace(found("C1", manufacturer="Other"), source="tme")
        with patch("inventree_smart_parts.api_clients.TMEClient") as tme:
            tme.return_value.search_by_mpn.return_value = other
            tme.return_value.search.return_value = [other]
            self.search.side_effect = lambda mpn: found(
                mpn, ("Capacitance", "100", "nF"), manufacturer=name
            )
            answer = self.check()
        self.assertEqual(len(answer["wrong"]), 1, answer)

    def test_what_cannot_be_compared(self):
        no_mpn = add_part("Plain")
        set_parameter(no_mpn, "Length", "mm", "5")
        no_manufacturer = self.add("C0", "7", "Depth", "mm")
        no_manufacturer.manufacturer_parts.update(manufacturer=None)
        self.add("C1", "100")
        self.add("C2", "7", "Height", "mm")
        self.add("C3", "7", "Width", "mm")
        answers = {"C2": found("C2"), "C3": found("C3", manufacturer="Other")}
        self.search.side_effect = answers.get
        reasons = [row["reason"] for row in self.check()["unchecked"]]
        self.assertEqual(
            reasons,
            [
                "It has no manufacturer with an MPN",
                "It has no manufacturer with an MPN",
                "No distributor has exactly C1",
                "No distributor has a value for Height",
                "No distributor has exactly C3",
            ],
        )

    def test_stops_without_answers_and_goes_on(self):
        parts = [self.add(f"C{i}", "100", f"P{i}") for i in range(8)]
        good = lambda mpn: found(mpn, (f"P{mpn[1:]}", "100", "nF"))

        def search(mpn):
            if mpn in ("C0", "C1"):
                return good(mpn)
            raise ValueError("Daily limit")

        self.search.side_effect = search
        with patch(f"{MODULE}.MAX_FAILURES", 3):
            answer = self.check()
        self.assertTrue(answer["complete"])
        self.assertEqual(answer["stopped_after"], parts[1].pk)
        self.assertEqual((answer["checked"], len(answer["wrong"])), (2, 2))
        self.assertEqual(answer["unchecked"], [])

        self.search.side_effect = good
        answer = self.check(after=answer["stopped_after"])
        self.assertEqual((answer["checked"], len(answer["wrong"])), (6, 6))
        self.assertIsNone(answer["stopped_after"])

    def test_one_distributor_without_answers(self):
        for i in range(4):
            self.add(f"C{i}", "100", f"P{i}")
        self.plugin.set_setting("TME_ENABLED", True)
        self.plugin.set_setting("TME_API_TOKEN", "made-up")
        self.plugin.set_setting("TME_API_SECRET", "made-up")
        self.search.side_effect = lambda mpn: None
        failing = patch("inventree_smart_parts.api_clients.TMEClient").start()
        failing.return_value.search.side_effect = ValueError("Wrong key")
        failing.return_value.search_by_mpn.side_effect = ValueError("Wrong key")
        with patch(f"{MODULE}.MAX_FAILURES", 2):
            answer = self.check()
        self.assertEqual((answer["checked"], answer["stopped_after"]), (4, None))
        self.assertIn("Wrong key", answer["unchecked"][0]["reason"])

    def test_steps(self):
        for i in range(7):
            self.add(f"C{i}", "100", f"P{i}")
        self.search.side_effect = lambda mpn: found(mpn, (f"P{mpn[1:]}", "100", "nF"))
        job = self.start()["job"]
        with patch(f"{MODULE}.STEP_SECONDS", -1):
            self.run_worker(steps=1)
            self.assertEqual(self.result(job)["checked"], 5)
            self.run_worker()
        self.assertEqual(len(self.result(job)["wrong"]), 7)

    def test_only_one_at_a_time(self):
        self.add("C1", "100")
        self.search.side_effect = lambda mpn: found(mpn, ("Capacitance", "100", "nF"))
        first = self.start()
        self.assertEqual(self.start(), first)
        self.assertEqual(DataOutput.objects.count(), 1)

        # Someone who may not see it is told why there is no other
        other = self.user_with("part.change")
        self.client.force_login(other)
        answer = self.client.post(API, "{}", "application/json")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("already running", answer.content.decode())

        self.client.force_login(self.user)
        self.run_worker()
        self.assertNotEqual(self.start()["job"], first["job"])

    def test_a_check_that_got_stuck_does_not_block(self):
        self.add("C1", "100")
        first = self.start()
        with patch(f"{MODULE}.STUCK_SECONDS", -1):
            self.assertNotEqual(self.start()["job"], first["job"])

    def test_viewing_parts_is_not_enough_to_start(self):
        self.add("C1", "100")
        self.client.force_login(self.user_with("part.view"))
        answer = self.client.post(API, "{}", "application/json")
        self.assertEqual(answer.status_code, 403)
        self.assertFalse(DataOutput.objects.exists())

    def test_nothing_to_check(self):
        answer = self.check()
        self.assertEqual((answer["complete"], answer["parts"]), (True, 0))

    def test_checks_of_others(self):
        job = self.start()["job"]
        other = get_user_model().objects.create_user("other", password="made-up")
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"{API}{job}/").status_code, 403)
        self.assertEqual(
            self.client.post(API, "{}", "application/json").status_code, 403
        )
        self.assertEqual(DataOutput.objects.count(), 1)


class McpValueCheckTest(McpTestCase):
    def test_through_mcp(self):
        part = add_part("LM358", "LM358")
        set_parameter(part, "Supply Current", "A", "20")
        self.offers = [found("LM358", ("Supply Current", "20", "mA"))]
        job = self.call("start_value_check")["job"]
        self.run_worker()
        answer = self.call("get_value_check", job_id=job)
        self.assertEqual(answer["wrong"][0]["distributor"], "20 mA")
        self.assertEqual(Parameter.objects.get().data, "20")
        self.assertIn(("testuser", "MCP", "Value check started"), self.entries())
