"""A value keeps its meaning when units are read and stored."""

import pytest

from inventree_smart_parts.services.parameter_normalizer import (
    is_stored,
    normalize_parameter,
    parameter_text,
    same_quantity,
)


@pytest.mark.parametrize(
    "name, value, unit, expected",
    [
        ("Capacitance", "10uF", "", ("10", "µF")),
        ("Capacitance", "0.00001", "F", ("10", "µF")),
        ("Resistance", "4k7", "", ("4.7", "kΩ")),
        ("Resistance", "4M7", "", ("4.7", "MΩ")),
        ("Resistance", "10KOhm", "", ("10", "kΩ")),
        ("Resistance", "10 \u2126", "", ("10", "Ω")),
        ("Resistance", "10R", "", ("10", "Ω")),
        ("Resistance", "10 OHMS", "", ("10", "Ω")),
        # A prefix without a unit is not metre or kelvin
        ("Resistance", "10M", "", ("10", "MΩ")),
        ("Resistance", "10k", "", ("10", "kΩ")),
        ("Resistance", "10k", "Ω", ("10", "kΩ")),
        ("Frequency", "10M", "Hz", ("10", "MHz")),
        ("Frequency", "10M", "", ("10M", "")),
        # Case makes a different unit
        ("Color Temperature", "3000K", "", ("3000", "K")),
        ("Transconductance", "50 mS", "", ("50 mS", "")),
        ("Lifetime", "2000h", "", ("2000h", "")),
        ("Gate Charge", "10 nC", "", ("10 nC", "")),
        ("Operating Temperature", "125C", "", ("125", "°C")),
        ("Rise Time", "50 ns", "", ("50", "ns")),
        ("Color", "Red", "", ("Red", "")),
    ],
)
def test_normalize(name, value, unit, expected):
    result = normalize_parameter(name, value, unit)

    assert (result.value, result.unit) == expected


def test_small_m_is_milli():
    result = normalize_parameter("Resistance", "4m7")

    assert (result.value, result.unit) == ("0.0047", "Ω")


@pytest.mark.parametrize(
    "value, unit, template_unit, expected",
    [
        ("100", "nF", "F", "100 nF"),
        ("100", "nF", "nF", "100"),
        ("100", "nF", "", "100 nF"),
        ("100", "", "F", "100"),
        ("100 nF", "F", "nF", "100 nF"),  # the text has its own unit
        ("X7R", "", "", "X7R"),
        # InvenTree only accepts a quantity if the template has a unit (#86)
        ("±10%", "", "%", "10"),
        ("+/- 5 %", "", "%", "5"),
        ("±10%", "", "", "±10%"),
        ("±0.1pF", "", "F", "0.1 pF"),
        ("0.1W, 1/10W", "", "W", "100 mW"),
        ("0.1W, 1/10W", "", "", "0.1W, 1/10W"),
        ("10V, 16V", "", "V", "10V, 16V"),
    ],
)
def test_text_to_store(value, unit, template_unit, expected):
    assert parameter_text(value, unit, template_unit) == expected


def test_a_stored_value_is_recognised():
    for text in ("10", "10%", "±10%"):
        assert is_stored(text, "%", "±10%", "")
    assert is_stored("0.1 W", "W", "0.1W, 1/10W", "")
    assert not is_stored("5", "%", "±10%", "")


def test_same_quantity():
    assert same_quantity("100 nF", "F", "0.1", "µF")
    assert not same_quantity("100", "F", "100", "nF")
