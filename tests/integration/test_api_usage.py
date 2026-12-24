"""Everyone can see how many requests are left at each distributor."""

import time
from unittest.mock import MagicMock, patch

from inventree_smart_parts.services import mapping_store

from .test_activity import LogTestCase

MODULE = "inventree_smart_parts"


class ApiUsageTest(LogTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting("MOUSER_ENABLED", True)
        self.plugin.set_setting("MOUSER_API_KEY", "made-up")
        self.plugin.set_setting("LCSC_ENABLED", False)
        self.http = patch("requests.Session.request").start()
        self.addCleanup(patch.stopall)
        patch(f"{MODULE}.api_clients.base.RateLimit.wait").start()
        self.answer({"SearchResults": {"Parts": []}})
        self.left()  # what other tests have left behind

    def answer(self, body, status=200, **headers):
        self.http.return_value = MagicMock(
            status_code=status, text=str(body), headers=headers
        )
        self.http.return_value.json.return_value = body

    def search(self, times=1):
        for _ in range(times):
            self.assertEqual(
                self.post("api/v1/raw-lookup/", {"mpn": "LM358"}).status_code, 200
            )

    def left(self, source="mouser"):
        return self.client.get("/plugin/smartparts/api/requests/").json()[source]

    def set_usage(self, **entry):
        mapping_store.save("API_USAGE", {"mouser": entry})

    def test_requests_are_counted(self):
        self.set_usage()
        self.search(3)
        used = self.http.call_count
        left = self.left()
        self.assertEqual((left["requests"], left["limit"]), (used, 1000))
        self.assertEqual(left["remaining"], 1000 - used)
        for page in ("", "settings/"):
            answer = self.client.get(f"/plugin/smartparts/{page}")
            self.assertContains(answer, f"{1000 - used} of 1000 requests left today")

    def test_only_the_last_24_hours_count(self):
        hour = int(time.time() // 3600)
        self.set_usage(hours={str(hour - 25): 500, str(hour - 3): 40})
        self.assertEqual(self.left()["remaining"], 960)

    def test_numbers_of_the_distributor(self):
        self.set_usage()
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 0)
        self.answer({}, **{"X-RateLimit-Limit": "5000", "X-RateLimit-Remaining": "70"})
        self.search()
        left = self.left()
        self.assertEqual((left["limit"], left["remaining"]), (5000, 70))
        self.assertTrue(left["low"])

    def test_limits_can_be_set(self):
        hour = str(int(time.time() // 3600))
        self.set_usage(hours={hour: 40})
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 5000)
        self.assertEqual(self.left()["text"], "4960 of 5000 requests left today")
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 0)
        left = self.left()
        self.assertEqual((left["limit"], left["remaining"]), (None, None))
        self.assertEqual(left["text"], "40 requests in the last 24 hours")

        # More than the distributor allows changes nothing
        self.set_usage(limit=1000, remaining=700, told=time.time())
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 9000)
        self.assertEqual(self.left()["text"], "700 of 1000 requests left today")
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 0)

        # A smaller share than the distributor allows, with 300 already used
        self.assertEqual(self.left()["remaining"], 700)
        self.plugin.set_setting("MOUSER_DAILY_LIMIT", 310)
        left = self.left()
        self.assertEqual((left["limit"], left["remaining"]), (310, 10))
        self.assertTrue(left["low"])

    def test_warning_once_before_the_end(self):
        hour = str(int(time.time() // 3600))
        self.set_usage(hours={hour: 895})
        self.search(8)
        entries = [message for _, _, message in self.entries() if "requests" in message]
        self.assertEqual(len(entries), 1, entries)
        self.assertRegex(entries[0], r"Requests to mouser: \d+ of 1000 requests left")

    def test_limit_reached_and_over(self):
        self.set_usage()
        self.answer("Maximum calls per day exceeded", 429, **{"Retry-After": "7200"})
        answer = self.post("api/v1/raw-lookup/", {"mpn": "LM358"})
        self.assertIn("daily limit is reached", answer.content.decode())
        left = self.left()
        self.assertTrue(left["reached"])
        self.assertIn("Daily limit reached until", left["text"])
        self.assertIn(
            f"Requests to mouser: {left['text']}",
            [entry[2] for entry in self.entries()],
        )

        with patch("time.time", return_value=time.time() + 7300):
            left = self.left()
        self.assertFalse(left["reached"])
        self.assertIsNone(left["remaining"])

        self.answer({"SearchResults": {"Parts": []}})
        self.search()
        self.assertFalse(self.left()["reached"])

    def test_role(self):
        self.user.is_superuser = False
        self.user.save()
        answer = self.client.get("/plugin/smartparts/api/requests/")
        self.assertEqual(answer.status_code, 403)
