"""Real categories of the distributors lead to the right InvenTree category."""

import json
from pathlib import Path

import pytest

from inventree_smart_parts.services import category_mapper
from inventree_smart_parts.services.category_kinds import KINDS

DATA = json.loads(
    (Path(__file__).parent.parent / "categories.json").read_text(encoding="utf-8")
)


@pytest.fixture
def use_tree(monkeypatch):
    """Use these categories instead of the ones in the database."""

    def use(paths, structural=()):
        ids = {path: number for number, path in enumerate(paths, 1)}
        tree = [
            {
                "id": number,
                "name": path.split(" > ")[-1],
                "full_path": path,
                "path_parts": path.split(" > "),
                "level": path.count(" > "),
                "structural": path in structural,
                "_parent_id": ids.get(path.rpartition(" > ")[0]),
            }
            for path, number in ids.items()
        ]
        monkeypatch.setattr(category_mapper, "get_category_tree", lambda: tree)

    return use


def choices(match):
    return [candidate["path"] for candidate in match.candidates]


@pytest.mark.parametrize("name", DATA["trees"])
def test_real_categories(use_tree, name):
    tree = DATA["trees"][name]
    use_tree(tree["categories"], tree["structural"])
    total, uncertain, wrong = 0, [], []
    for sample in DATA["samples"]:
        expected = sample["expected"][name]
        expected = expected if isinstance(expected, list) else [expected]
        for source, categories in sample["names"].items():
            for category in categories:
                total += 1
                match = category_mapper.find_category(category)
                line = f"{source}: {category} -> {match.path or choices(match)}"
                if (match.path or None) in expected:
                    continue
                if set(expected) & set(choices(match)):
                    uncertain.append(line)
                else:
                    wrong.append(line)
    assert not wrong, "\n".join(wrong)
    assert len(uncertain) <= total * 0.05, "\n".join(uncertain)


def test_a_tie_is_not_decided(use_tree):
    use_tree(["Resistors", "Circuit Protection"])

    match = category_mapper.find_category("Varistors")

    assert match.id is None
    assert choices(match) == ["Circuit Protection", "Resistors"]
    # The distributor says more here
    match = category_mapper.find_category("Circuit Protection > Varistors")
    assert match.path == "Circuit Protection"


def test_the_direction_of_a_converter(use_tree):
    use_tree(["ADCs", "DACs"])

    assert category_mapper.find_category("Analog to Digital Converters").id == 1
    assert category_mapper.find_category("Digital to Analog Converters").id == 2


@pytest.mark.parametrize(
    "adc, dac",
    [
        ("Analog-Digital-Wandler", "Digital-Analog-Wandler"),
        ("Analog/Digital-Umsetzer", "Digital/Analog-Umsetzer"),
        ("Analogdigitalwandler", "Digitalanalogwandler"),
        ("Analog-Digital Converters", "Digital-Analog Converters"),
    ],
)
def test_long_names_of_converters(use_tree, adc, dac):
    use_tree([dac, "Analog/Digital ICs", adc])

    assert category_mapper.find_category("Analog-in-Digital-Wandler - ADC").path == adc
    assert category_mapper.find_category("Digital to Analog Converters").path == dac


def test_a_structural_category_is_never_used(use_tree):
    paths = ["Resistors", "Resistors > SMD", "Resistors > THT"]
    use_tree(paths, structural=["Resistors"])

    assert category_mapper.find_category("Thick Film Resistors - SMD").id == 2
    assert choices(category_mapper.find_category("Resistors")) == paths[1:]


def test_categories_outside_the_vocabulary(use_tree):
    use_tree(["Screws & Nuts", "Cable Ties", "Capacitors"])

    assert category_mapper.find_category("Hardware > Cable Ties").id == 2
    assert category_mapper.find_category("Screws").id == 1
    assert category_mapper.find_category("Labels") == category_mapper.CategoryMatch()


def test_synonyms_of_the_user(use_tree):
    use_tree(["Own Stuff", "Capacitors"])

    assert category_mapper.find_category("MLCC - SMD/SMT").path == "Capacitors"
    match = category_mapper.find_category(
        "MLCC - SMD/SMT", synonyms={"MLCC": "Own Stuff"}
    )
    assert match.path == "Own Stuff"


def test_a_learned_mapping_wins(use_tree):
    use_tree(["Capacitors", "Odd", "Odd > Things"])

    match = category_mapper.find_category("MLCC", learned={"MLCC": "Odd/Things"})
    assert (match.path, match.score) == ("Odd > Things", 100)
    # The category was deleted
    assert category_mapper.find_category("MLCC", learned={"MLCC": "Gone"}).id == 1


def test_every_kind_leads_to_known_ones():
    for name, kind in KINDS.items():
        for step in kind.more_general:
            for other in step.split("|"):
                assert other in KINDS, f"{name} -> {other}"
