"""Distributors and the rows of a batch are searched at the same time."""

from threading import Barrier
from unittest.mock import patch

from part.models import Part

from .test_import import add_part, found
from .test_part_search import CLIENTS, SearchTestCase

JOBS = "inventree_smart_parts.batch.jobs"


class ParallelSearchTest(SearchTestCase):
    def meet(self, count, result=lambda term: None):
        """Let every search wait until as many are running, or fail."""
        barrier = Barrier(count)

        def search(term):
            barrier.wait(timeout=5)
            return result(term)

        return search

    def test_all_distributors_are_asked_at_the_same_time(self):
        together = self.meet(len(CLIENTS))
        for name in CLIENTS.values():
            client = self.clients[name].return_value
            client.search_by_mpn.side_effect = together
            client.search.side_effect = self.meet(1, lambda term: [])
        answer = self.post("api/search/", {"mpn": "LM358"}).json()
        self.assertEqual(answer["sources"], {source: None for source in CLIENTS})

        # The similar parts, and the choice among them
        together = self.meet(len(CLIENTS), lambda term: [])
        for name in CLIENTS.values():
            client = self.clients[name].return_value
            client.search_by_mpn.side_effect = None
            client.search.side_effect = together
        for body in ({"mpn": "LM358"}, {"mpn": "LM358", "manufacturer": "TI"}):
            with self.subTest(body):
                answer = self.post("api/search/", body).json()
                self.assertEqual(
                    answer["sources"], {source: None for source in CLIENTS}
                )

    def test_clients_are_reused_until_the_settings_change(self):
        client = self.clients["MouserClient"]
        self.plugin.set_setting("MOUSER_API_KEY", "one")
        for _ in range(2):
            self.post("api/search/", {"mpn": "LM358"})
        client.assert_called_once_with(api_key="one")

        self.plugin.set_setting("MOUSER_API_KEY", "two")
        self.post("api/search/", {"mpn": "LM358"})
        client.assert_called_with(api_key="two")


class BatchSearchTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        for source in CLIENTS:
            self.plugin.set_setting(f"{source.upper()}_ENABLED", source == "lcsc")
        self.search = self.clients["LCSCClient"].return_value.search_by_mpn
        self.search.side_effect = found

    def searched(self):
        return [call.args[0] for call in self.search.call_args_list]

    def test_rows_are_searched_at_the_same_time(self):
        barrier = Barrier(3)

        def search(mpn):
            barrier.wait(timeout=5)
            return found(mpn)

        self.search.side_effect = search
        job_id = self.upload("LM358", "NE555", "TL072")
        self.run_worker()
        self.assertEqual(self.job(job_id)["created"], 3)
        self.assertEqual(
            list(Part.objects.order_by("pk").values_list("name", flat=True)),
            ["LM358", "NE555", "TL072"],
        )

    def test_nothing_is_searched_in_vain(self):
        add_part("NE555", "NE555")
        job_id = self.upload("LM358", "NE555", "LM358", "TL072")
        self.run_worker()

        job = self.job(job_id)
        self.assertEqual((job["created"], job["skipped"]), (2, 2))
        self.assertCountEqual(self.searched(), ["LM358", "TL072"])

    def test_what_was_searched_is_used_when_the_time_is_up(self):
        self.upload(*[f"MPN{number}" for number in range(12)])
        with patch(f"{JOBS}.time.monotonic", side_effect=[0, 1] + [99] * 50):
            self.run_worker(steps=1)

        self.assertEqual(Part.objects.count(), len(self.searched()))
        self.assertTrue(1 < Part.objects.count() < 12)
