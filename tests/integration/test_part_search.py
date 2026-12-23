"""Dashboard, API, batch and connection test ask the distributors in the same way."""

from unittest.mock import DEFAULT, patch

from part.models import Part

from inventree_smart_parts.api_clients.base import PartData

from .test_create import CreateTestCase
from .test_import import found

CLIENTS = {
    "mouser": "MouserClient",
    "digikey": "DigiKeyClient",
    "lcsc": "LCSCClient",
    "element14": "Element14Client",
    "tme": "TMEClient",
}


class SearchTestCase(CreateTestCase):
    def setUp(self):
        super().setUp()
        for source in CLIENTS:
            self.plugin.set_setting(f"{source.upper()}_ENABLED", True)
        clients = patch.multiple(
            "inventree_smart_parts.api_clients",
            **{name: DEFAULT for name in CLIENTS.values()},
        )
        self.clients = clients.start()
        self.addCleanup(clients.stop)
        for source in CLIENTS:
            self.answer(source, None)
            self.clients[CLIENTS[source]].return_value.search.return_value = []

    def answer(self, source, answer):
        search = self.clients[CLIENTS[source]].return_value.search_by_mpn
        search.side_effect = answer if isinstance(answer, Exception) else None
        search.return_value = answer

    def similar(self, source, *parts):
        """Let a source have these parts, of which it takes the first one."""
        self.answer(source, parts[0])
        self.clients[CLIENTS[source]].return_value.search.return_value = list(parts)

    def run_batch(self, mpn="LM358"):
        from inventree_smart_parts.batch.importer import _process_single_row

        return _process_single_row({"mpn": mpn}, 1, self.plugin)


class PartSearchTest(SearchTestCase):
    def test_every_source_is_asked_everywhere(self):
        for path in ("api/search/", "api/v1/import/", "api/v1/raw-lookup/"):
            with self.subTest(path):
                sources = self.post(path, {"mpn": "LM358", "full_response": True})
                self.assertEqual(
                    sources.json()["sources"], {source: None for source in CLIENTS}
                )
        for source in ("element14", "tme"):
            with self.subTest(source):
                part = found(f"{source}1")
                part.source = source
                self.answer(source, part)
                self.assertEqual(self.run_batch(part.mpn).status, "success")
                self.answer(source, None)

    def test_disabled_source(self):
        self.plugin.set_setting("TME_ENABLED", False)
        sources = self.post("api/search/", {"mpn": "LM358"}).json()["sources"]
        self.assertNotIn("tme", sources)
        sources = self.post("api/v1/raw-lookup/", {"mpn": "LM358"}).json()["sources"]
        self.assertEqual(sources["tme"], {"error": "disabled"})

    def test_batch_says_why_nothing_was_found(self):
        self.plugin.set_setting("MOUSER_API_KEY", "wrong")
        self.answer("mouser", ValueError("Wrong key"))
        row = self.run_batch()
        self.assertEqual(row.status, "error")
        self.assertIn("mouser: Wrong key", row.error)

    def test_keys_are_not_in_error_messages(self):
        self.plugin.set_setting("MOUSER_API_KEY", "secret-key")
        self.answer(
            "mouser", ValueError("403 for https://example.com/?apiKey=secret-key")
        )

        answer = self.post("api/search/", {"mpn": "LM358"}).json()
        self.assertEqual(
            answer["sources"]["mouser"]["error"],
            "403 for https://example.com/?apiKey=***",
        )
        self.assertNotIn("secret-key", self.run_batch().error)

    def test_connection_test_uses_the_settings(self):
        self.plugin.set_setting("ELEMENT14_STORE", "de.farnell.com")
        client = self.clients["Element14Client"]
        client.return_value.test_connection.return_value = {
            "success": True,
            "message": "OK",
        }
        answer = self.client.get("/plugin/smartparts/api/test-connection/element14/")
        self.assertTrue(answer.json()["success"])
        self.assertEqual(client.call_args.kwargs["store_name"], "de.farnell.com")
        answer = self.client.get("/plugin/smartparts/api/test-connection/other/")
        self.assertEqual(answer.status_code, 400)


def offer(source, mpn, manufacturer="Infineon", **values):
    return PartData(
        mpn=mpn,
        manufacturer=manufacturer,
        source=source,
        supplier_name=source,
        supplier_sku=f"{source}-{mpn}",
        **values,
    )


class SimilarPartsTest(SearchTestCase):
    """Without an exact match nothing is taken, the similar parts are offered."""

    def setUp(self):
        super().setUp()
        self.similar(
            "mouser",
            offer("mouser", "S29GL256P90TFCR10", stock_available=7),
            offer("mouser", "S29GL128P90TFCR10"),
            offer("mouser", "LM358"),
        )
        self.similar(
            "lcsc",
            offer("lcsc", "S29GL256P90TFCR10", "Infineon Technologies"),
            offer("lcsc", "S29GL256P90TFCR10", "Other"),
        )

    def test_dashboard_offers_the_similar_parts(self):
        answer = self.post("api/search/", {"mpn": "TFCR"}).json()

        self.assertIsNone(answer["merged"])
        self.assertEqual(
            [
                (part["mpn"], part["manufacturer"], len(part["offers"]))
                for part in answer["candidates"]
            ],
            [
                ("S29GL128P90TFCR10", "Infineon", 1),
                ("S29GL256P90TFCR10", "Infineon", 2),
                ("S29GL256P90TFCR10", "Other", 1),
            ],
        )
        self.assertEqual(
            answer["candidates"][1]["offers"][0],
            {"supplier": "mouser", "sku": "mouser-S29GL256P90TFCR10", "stock": 7},
        )

    def test_one_similar_part_is_not_taken_either(self):
        self.answer("lcsc", None)
        self.clients["LCSCClient"].return_value.search.return_value = []
        self.similar("mouser", offer("mouser", "S29GL256P90TFCR10"))

        answer = self.post("api/search/", {"mpn": "TFCR"}).json()
        self.assertIsNone(answer["merged"])
        self.assertEqual(len(answer["candidates"]), 1)

    def test_choice_is_the_part_of_the_manufacturer(self):
        choice = {"mpn": "S29GL256P90TFCR10", "manufacturer": "Other"}
        answer = self.post("api/search/", choice).json()

        self.assertEqual(answer["merged"]["manufacturer"], "Other")
        self.assertEqual(answer["candidates"], [])
        self.assertIsNone(answer["sources"]["mouser"])

    def test_choice_has_all_distributors(self):
        choice = {"mpn": "S29GL256P90TFCR10", "manufacturer": "Infineon"}
        merged = self.post("api/search/", choice).json()["merged"]

        self.assertEqual(
            {item["supplier_name"] for item in merged["supplier_data"]},
            {"mouser", "lcsc"},
        )

    def test_exact_match_is_taken(self):
        for number in ("s29gl256p90tfcr10 ", "mouser-S29GL256P90TFCR10"):
            with self.subTest(number):
                answer = self.post("api/search/", {"mpn": number}).json()
                self.assertEqual(answer["merged"]["mpn"], "S29GL256P90TFCR10")
                self.assertEqual(answer["candidates"], [])

    def test_api_and_batch_create_nothing(self):
        answer = self.post(
            "api/v1/import/", {"mpn": "TFCR", "auto_create": True}
        ).json()
        self.assertEqual((answer["found"], answer["created"]), (False, False))
        self.assertEqual(len(answer["candidates"]), 3)
        self.assertIn("No exact match", answer["message"])

        row = self.run_batch("TFCR")
        self.assertEqual(row.status, "error")
        self.assertIn("Similar: S29GL128P90TFCR10, S29GL256P90TFCR10", row.error)
        self.assertFalse(Part.objects.exists())

    def test_failed_source_is_named_and_not_asked_again(self):
        self.answer("tme", ValueError("Wrong token"))

        answer = self.post("api/search/", {"mpn": "TFCR"}).json()
        self.assertEqual(answer["sources"]["tme"], {"error": "Wrong token"})
        self.assertEqual(len(answer["candidates"]), 3)
        self.clients["TMEClient"].return_value.search.assert_not_called()
