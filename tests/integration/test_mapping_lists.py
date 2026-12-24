"""Checks that the mapping lists can grow without limit, outside the settings."""

from unittest.mock import patch

from inventree_smart_parts.api_clients.base import PartData, PartParameter
from inventree_smart_parts.services.category_mapper import learn_category_mapping
from inventree_smart_parts.services import mapping_store
from inventree_smart_parts.services.data_merger import merge_part_data
from part.models import Part, PartCategory
from plugin import registry
from plugin.models import PluginConfig, PluginSetting

from .base import SmartPartsTestCase

LISTS = {
    "CATEGORY_SYNONYMS": "synonyms",
    "LEARNED_CATEGORY_MAPPINGS": "categories",
    "LEARNED_PARAMETER_MAPPINGS": "parameters",
}
KEYS = [*LISTS, "TRACKED_UNKNOWN_PARAMETERS"]
URL = "/plugin/smartparts/api/v1/mapping-lists/"


class MappingListTest(SmartPartsTestCase):
    superuser = True

    def read(self, key):
        return mapping_store.load(key)

    def change(self, **entry):
        return self.client.post(URL, entry, content_type="application/json")

    def store_as_old_setting(self, key, value):
        """Store a list the way SmartParts 1.2.0 did."""
        PluginSetting.objects.create(
            plugin=PluginConfig.objects.get(key="smartparts"), key=key, value=value
        )

    def merge(self, *names):
        """Merge a distributor answer that has these parameters."""
        parameters = [PartParameter(name=name, value="1") for name in names]
        part = PartData(mpn="X1", source="mouser", parameters=parameters)
        return merge_part_data([part], ["mouser"])

    def test_lists_are_not_plugin_settings(self):
        settings = registry.get_plugin("smartparts").SETTINGS

        self.assertEqual([key for key in KEYS if key in settings], [])

    def test_long_lists_are_saved_completely(self):
        long_list = {f"Distributor name {i}": f"Name {i}" for i in range(500)}
        PartCategory.objects.create(name="Diodes")

        for key, name in LISTS.items():
            with self.subTest(key=key):
                mapping_store.save(key, long_list)
                self.change(list=name, name="One more", value="Diodes")
                self.assertEqual(len(self.read(key)), 501)
                self.assertEqual(len(self.client.get(URL).json()[name]), 501)

    def test_only_one_entry_is_changed(self):
        mapping_store.save("CATEGORY_SYNONYMS", {"Bead": "Ferrite", "MLCC": "Chip"})
        self.client.get(URL)
        # Learned while an administrator has the lists open
        mapping_store.update("CATEGORY_SYNONYMS", lambda old: {**old, "New": "Entry"})

        self.change(list="synonyms", name="MLCC", value="Ceramic Capacitor")
        answer = self.change(list="synonyms", name="Bead", remove=True)

        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(
            self.read("CATEGORY_SYNONYMS"),
            {"MLCC": "Ceramic Capacitor", "New": "Entry"},
        )

    def test_a_category_must_exist_and_hold_parts(self):
        group = PartCategory.objects.create(name="Passive", structural=True)
        PartCategory.objects.create(name="Resistors", parent=group)
        entry = {"list": "categories", "name": "Chip Resistor - SMD"}

        for value in ("Nothing", "Passive", ""):
            with self.subTest(value):
                self.assertEqual(self.change(**entry, value=value).status_code, 400)
        answer = self.change(**entry, value="passive/resistors").json()

        self.assertEqual(answer["categories"][0]["value"], "Passive > Resistors")
        self.assertEqual(answer["category_choices"], ["Passive > Resistors"])

    def test_entries_without_their_category_are_marked(self):
        PartCategory.objects.create(name="Diodes")
        mapping_store.save("LEARNED_CATEGORY_MAPPINGS", {"a": "diodes", "b": "Gone"})

        rows = self.client.get(URL).json()["categories"]

        self.assertEqual([row["missing"] for row in rows], [False, True])
        self.assertEqual([row["value"] for row in rows], ["Diodes", "Gone"])

    def test_unknown_parameters_are_mapped_or_ignored(self):
        self.merge("Strange (V)", "Useless", "Other")
        self.merge("Useless")
        unknown = self.client.get(URL).json()["unknown_parameters"]
        self.assertEqual(unknown[0], {"name": "useless", "count": 2})

        self.change(list="parameters", name="strange v", value="Voltage")
        answer = self.change(list="parameters", name="Useless", ignored=True).json()

        self.assertEqual(answer["unknown_parameters"], [{"name": "other", "count": 1}])
        merged = self.merge("Strange (V)", "useless")
        self.assertEqual([p.name for p in merged.parameters], ["Voltage"])
        # Another spelling changes the same rule
        self.change(list="parameters", name="Strange (V)", value="Current")
        self.assertEqual(len(self.read("LEARNED_PARAMETER_MAPPINGS")), 2)

    def test_only_administrators(self):
        entry = {"list": "synonyms", "name": "a", "value": "b"}
        self.user.is_superuser = self.user.is_staff = False
        self.user.save()
        self.assignRole("part_category.change")
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.change(**entry).status_code, 403)

        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.change(**entry).status_code, 200)

    def test_import_with_many_unknown_parameters(self):
        names = [f"strange parameter {i}" for i in range(200)]

        self.merge(*names)
        self.merge(names[0])

        unknown = self.read("TRACKED_UNKNOWN_PARAMETERS")
        self.assertEqual(len(unknown), 200)
        self.assertEqual((unknown[names[0]], unknown[names[1]]), (2, 1))

    def test_learned_and_ignored_parameters_are_applied(self):
        mapping_store.save(
            "LEARNED_PARAMETER_MAPPINGS",
            {
                "Strange (V)": {"canonical_name": "Voltage", "is_ignored": False},
                "Old style": "Current",
                "Useless": {"canonical_name": "", "is_ignored": True},
            },
        )

        merged = self.merge("strange v", "old style", "useless")

        self.assertEqual([p.name for p in merged.parameters], ["Voltage", "Current"])
        self.assertEqual(self.read("TRACKED_UNKNOWN_PARAMETERS"), {})

    def test_many_category_corrections_are_learned(self):
        expected = {f"Distributor > Category {i}": f"Parts/{i}" for i in range(100)}

        for category, path in expected.items():
            learn_category_mapping(category, path)

        self.assertEqual(self.read("LEARNED_CATEGORY_MAPPINGS"), expected)

    def test_entries_from_the_old_settings_are_kept(self):
        for key in KEYS:
            self.store_as_old_setting(key, '{"old": "entry"}')

        for key in KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.read(key), {"old": "entry"})

        learn_category_mapping("new", "Parts/New")
        self.assertEqual(
            self.read("LEARNED_CATEGORY_MAPPINGS"), {"old": "entry", "new": "Parts/New"}
        )

    def test_old_synonyms_can_be_a_list_of_pairs(self):
        self.store_as_old_setting(
            "CATEGORY_SYNONYMS", '[{"from": "MLCC", "to": "Ceramic Capacitor"}]'
        )

        self.assertEqual(self.read("CATEGORY_SYNONYMS"), {"MLCC": "Ceramic Capacitor"})

    def test_deleted_entries_do_not_come_back_from_the_old_settings(self):
        self.store_as_old_setting("CATEGORY_SYNONYMS", '{"old": "entry"}')

        self.change(list="synonyms", name="old", remove=True)

        self.assertEqual(self.read("CATEGORY_SYNONYMS"), {})

    def test_lists_survive_a_plugin_restart(self):
        mapping_store.save("CATEGORY_SYNONYMS", {"MLCC": "Ceramic Capacitor"})

        registry.set_plugin_state("smartparts", False)
        registry.set_plugin_state("smartparts", True)
        registry.reload_plugins(full_reload=True, collect=True)

        self.assertEqual(self.read("CATEGORY_SYNONYMS"), {"MLCC": "Ceramic Capacitor"})

    def test_learned_category_is_used_by_search_and_import(self):
        # Loading the plugins again replaces the modules, so import them here.
        from inventree_smart_parts.batch.importer import _process_single_row

        package = "inventree_smart_parts"
        category = PartCategory.objects.create(name="Odd parts")
        learn_category_mapping("Unrelated > Name", "Odd parts")
        found = PartData(
            mpn="X1",
            manufacturer="ACME",
            description="Test part",
            category="Unrelated > Name",
            source="lcsc",
        )

        # Mouser and DigiKey are not asked, because they have no API key.
        with (
            patch(f"{package}.api_clients.LCSCClient.search_by_mpn", lambda *_: found),
        ):
            for url, field in (
                ("api/search/", "category_match"),
                ("api/v1/import/", "category_suggestion"),
            ):
                with self.subTest(url=url):
                    match = self.client.post(
                        f"/plugin/smartparts/{url}",
                        {"mpn": "X1", "dry_run": True},
                        content_type="application/json",
                    ).json()[field]
                    self.assertEqual((match["id"], match["score"]), (category.pk, 100))

            row = _process_single_row(
                {"mpn": "X1"}, 1, registry.get_plugin("smartparts")
            )

        self.assertEqual(Part.objects.get(pk=row.part_id).category, category)

    def test_a_batch_does_not_guess_the_category(self):
        from inventree_smart_parts.batch.importer import _process_single_row

        names = ("Resistors", "Circuit Protection", "Uncategorized")
        *_, default = [PartCategory.objects.create(name=name) for name in names]
        found = PartData(
            mpn="X2",
            manufacturer="ACME",
            description="Test part",
            category="Varistors",
            source="lcsc",
        )

        with patch(
            "inventree_smart_parts.api_clients.LCSCClient.search_by_mpn",
            lambda *_: found,
        ):
            row = _process_single_row(
                {"mpn": "X2"}, 1, registry.get_plugin("smartparts")
            )

        self.assertEqual(Part.objects.get(pk=row.part_id).category, default)
        self.assertIn("not certain: Circuit Protection or Resistors", row.message)
