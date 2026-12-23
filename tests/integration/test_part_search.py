"""Dashboard, API, batch and connection test ask the distributors in the same way."""

from unittest.mock import DEFAULT, patch

from .test_create import CreateTestCase
from .test_import import found

CLIENTS = {
    "mouser": "MouserClient",
    "digikey": "DigiKeyClient",
    "lcsc": "LCSCClient",
    "element14": "Element14Client",
    "tme": "TMEClient",
}


class PartSearchTest(CreateTestCase):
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

    def answer(self, source, answer):
        search = self.clients[CLIENTS[source]].return_value.search_by_mpn
        search.side_effect = answer if isinstance(answer, Exception) else None
        search.return_value = answer

    def run_batch(self, mpn="LM358"):
        from inventree_smart_parts.batch.importer import _process_single_row

        return _process_single_row({"mpn": mpn}, 1, self.plugin)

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
