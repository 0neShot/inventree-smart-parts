"""
The kinds of parts that distributors sort by, and the words they use for them.

category_mapper.py looks for the kind in the category of the distributor and in the
categories of InvenTree, so that "MLCC - SMD/SMT" and "Keramikkondensatoren" are the
same. If InvenTree has no category for a kind, the more general kinds follow.

To add words, add a phrase to the kind. All words of a phrase must be there, in any
order. The longest phrase wins, so {"led driver"} is not an LED. "~" finds a word
inside a longer one, for German compounds. Write singular words in lower case, with
ae, oe, ue and ss. tests/categories.json has real categories to try it with.
"""

from typing import Dict, List, NamedTuple, Tuple


class Kind(NamedTuple):
    # Used in this order if there is no category for this kind. For "a|b" both fit
    # equally well, so the user has to decide if InvenTree has a category for each.
    more_general: Tuple[str, ...]
    phrases: Tuple[str, ...]


def _kind(more_general: str, *phrases: str) -> Kind:
    return Kind(tuple(more_general.split()), phrases)


KINDS: Dict[str, Kind] = {
    # Capacitors
    "capacitor": _kind("", "capacitor", "cap", "~kondensator"),
    "ceramic_capacitor": _kind(
        "capacitor",
        "ceramic capacitor",
        "mlcc",
        "~keramikkondensator",
        "~vielschichtkondensator",
        "~kondensator keramikschicht",
        "~kondensator keramik",
    ),
    "electrolytic_capacitor": _kind(
        "capacitor",
        "electrolytic capacitor",
        "aluminum capacitor",
        "~elektrolytkondensator",
        "elko",
        "~kondensator elektrolyt",
    ),
    "polymer_capacitor": _kind(
        "electrolytic_capacitor",
        "polymer capacitor",
        "aluminum polymer capacitor",
        "tantalum polymer capacitor",
        "~polymerkondensator",
        "~kondensator polymer",
    ),
    "tantalum_capacitor": _kind(
        "capacitor", "tantalum capacitor", "~tantalkondensator", "~kondensator tantal"
    ),
    "film_capacitor": _kind(
        "capacitor",
        "film capacitor",
        "polypropylene capacitor",
        "~folienkondensator",
        "~filmkondensator",
        "~kondensator folie",
    ),
    "supercapacitor": _kind(
        "capacitor",
        "supercapacitor",
        "super capacitor",
        "edlc",
        "~superkondensator",
        "~ultrakondensator",
        "ultra ~kondensator",
    ),
    # Resistors
    "resistor": _kind("", "resistor", "~widerstand", "~widerstaend"),
    "resistor_array": _kind(
        "resistor",
        "resistor array",
        "resistor network",
        "~widerstandsnetz",
        "~widerstandsarray",
    ),
    "current_sense_resistor": _kind(
        "resistor", "current sense resistor", "shunt resistor", "~shuntwiderst"
    ),
    "potentiometer": _kind(
        "resistor",
        "potentiometer",
        "trimmer",
        "variable resistor",
        "trimmer resistor",
        "rheostat",
        "~trimmwiderst",
        "~trimmerwiderst",
    ),
    "thermistor": _kind("resistor|sensor", "thermistor", "~thermistor"),
    "ntc": _kind("thermistor", "ntc", "ntc thermistor", "~heissleiter"),
    "ptc": _kind("thermistor", "ptc", "ptc thermistor", "~kaltleiter"),
    "varistor": _kind("protection|resistor", "varistor", "mov"),
    # Inductors
    "inductor": _kind(
        "",
        "inductor",
        "coil",
        "choke",
        "~induktivitaet",
        "~drossel",
        "spule",
        "spulen",
    ),
    "power_inductor": _kind(
        "inductor", "power inductor", "~leistungsinduktivitaet", "~speicherdrossel"
    ),
    "ferrite_bead": _kind(
        "inductor filter",
        "ferrite bead",
        "ferrite",
        "ferrite bead filter",
        "~ferritperle",
        "~ferrit",
    ),
    "common_mode_choke": _kind(
        "filter inductor",
        "common mode choke",
        "common mode filter",
        "~gleichtaktdrossel",
    ),
    "transformer": _kind("inductor", "transformer", "~transformator", "~uebertrager"),
    "filter": _kind("", "filter", "emi", "emi filter", "~entstoerfilter"),
    # Frequency
    "crystal": _kind("oscillator", "crystal", "~schwingquarz", "~quarz"),
    "oscillator": _kind("crystal", "oscillator", "~oszillator"),
    "resonator": _kind(
        "crystal oscillator", "resonator", "ceramic resonator", "~resonator"
    ),
    # Diodes
    "diode": _kind("discrete", "diode", "~diode"),
    "standard_diode": _kind(
        "diode",
        "standard diode",
        "switching diode",
        "signal diode",
        "rectifier diode",
        "rectifier",
        "~gleichrichter",
        "~schaltdiode",
        "~signaldiode",
    ),
    "bridge_rectifier": _kind(
        "diode",
        "bridge rectifier",
        "bridge rectifier diode",
        "~brueckengleichrichter",
        "~gleichrichterbruecke",
    ),
    "schottky_diode": _kind(
        "diode",
        "schottky",
        "schottky diode",
        "schottky rectifier",
        "schottky diode rectifier",
        "schottky ~diode",
        "schottky ~diode ~gleichrichter",
        "~schottkydiode",
    ),
    "zener_diode": _kind(
        "diode", "zener", "zener diode", "zener ~diode", "~zenerdiode"
    ),
    "tvs": _kind(
        "diode|protection",
        "tvs",
        "tvs diode",
        "tvs ~diode",
        "esd",
        "esd protection",
        "esd protection diode",
        "esd suppressor diode",
        "transient voltage suppressor",
        "esd ~schutzdiode",
        "~suppressordiode",
    ),
    "led": _kind(
        "optoelectronics diode", "led", "light emitting diode", "~leuchtdiode"
    ),
    # Transistors
    "transistor": _kind("discrete", "transistor", "~transistor"),
    "mosfet": _kind(
        "transistor",
        "mosfet",
        "fet",
        "mosfet transistor",
        "fet transistor",
        "mosfet module",
        "~feldeffekttransistor",
    ),
    "bjt": _kind(
        "transistor",
        "bjt",
        "npn",
        "pnp",
        "bipolar transistor",
        "bipolar",
        "~bipolartransistor",
    ),
    "jfet": _kind("transistor", "jfet", "jfet transistor"),
    "igbt": _kind(
        "transistor", "igbt", "igbt transistor", "igbt transistor module", "igbt module"
    ),
    "thyristor": _kind(
        "discrete transistor", "thyristor", "triac", "scr", "diac", "~thyristor"
    ),
    "discrete": _kind("", "discrete semiconductor", "~diskret ~halbleiter"),
    # Integrated circuits
    "ic": _kind(
        "",
        "ic",
        "integrated circuit",
        "~integriert ~schaltung",
        "~integriert ~schaltkreis",
    ),
    "microcontroller": _kind(
        "ic",
        "microcontroller",
        "mcu",
        "microprocessor",
        "mpu",
        "soc",
        "embedded processor",
        "embedded processor controller",
        "~mikrocontroller",
        "~mikroprozessor",
        "dsp",
        "digital signal processor",
        "digital ~signalprozessor",
        "~signalprozessor",
    ),
    "programmable_logic": _kind(
        "ic", "programmable logic", "programmable logic ic", "fpga", "cpld"
    ),
    "memory": _kind(
        "ic",
        "memory",
        "eeprom",
        "eprom",
        "sram",
        "dram",
        "fram",
        "flash",
        "nor flash",
        "nand flash",
        "speicher",
        "~datenspeicher",
        "~flashspeicher",
        "~speicherbaustein",
    ),
    "logic": _kind(
        "ic",
        "logic",
        "logic ic",
        "logic gate",
        "gate inverter",
        "flip flop",
        "latch",
        "shift register",
        "logic counter",
        "counter divider",
        "level shifter",
        "level translator",
        "voltage level translator",
        "translator level shifter",
        "logic buffer driver receiver",
        "logic buffer driver receiver transceiver",
        "logik",
        "~logikgatter",
        "~logikbaustein",
        "~schieberegister",
        "~pegelwandler",
        "multivibrator",
        "decoder",
        "logic signal switch multiplexer decoder",
        "encoder decoder multiplexer demultiplexer",
    ),
    "interface": _kind(
        "ic",
        "interface",
        "interface ic",
        "transceiver",
        "can transceiver",
        "ethernet transceiver",
        "driver receiver transceiver",
        "interface controller",
        "can controller",
        "io expander",
        "uart",
        "rs485",
        "rs422",
        "rs232",
        "usb converter",
        "usb",
        "codec",
        "schnittstelle",
        "~schnittstelle",
    ),
    "analog_switch": _kind(
        "interface",
        "analog switch",
        "analog switch ic",
        "multiplexer",
        "analog switch multiplexer",
        "multiplexer switch ic",
        "multiplex switch ic",
        "~analogschalter",
        "multiplex schalter",
    ),
    "amplifier": _kind("ic", "amplifier", "amp", "linear amplifier", "~verstaerker"),
    "opamp": _kind(
        "amplifier",
        "opamp",
        "operational amplifier",
        "fet input amplifier",
        "~operationsverstaerker",
        "~praezisionsverstaerker",
    ),
    "instrumentation_amplifier": _kind(
        "opamp",
        "instrumentation amplifier",
        "~instrumentenverstaerker",
        "~instrumentierungsverstaerker",
    ),
    "audio_amplifier": _kind("amplifier", "audio amplifier", "~audioverstaerker"),
    "comparator": _kind("amplifier", "comparator", "analog comparator", "~komparator"),
    "data_converter": _kind(
        "ic", "data converter", "data acquisition", "~datenwandler"
    ),
    "adc": _kind(
        "data_converter",
        "adc",
        "analog digital converter",
        "analog digital converter adc",
        "analog digital wandler",
        "ad wandler",
    ),
    "dac": _kind(
        "data_converter",
        "dac",
        "digital analog converter",
        "digital analog wandler",
        "da wandler",
    ),
    "clock": _kind(
        "ic",
        "clock",
        "timing",
        "clock timing",
        "timer",
        "clock timer ic",
        "clock timer",
        "timer counter",
        "real time clock",
        "rtc",
        "clock generator",
        "clock buffer",
        "pll",
        "~taktgenerator",
        "~taktgeber",
        "~taktsignal",
        "~zeitgeber",
        "~echtzeituhr",
    ),
    "motor_driver": _kind(
        "ic",
        "motor driver",
        "motor driver controller",
        "stepper motor driver",
        "motor controller",
        "motor treiber",
        "motor ~zuendungscontroller treiber",
        "~motortreiber",
    ),
    "gate_driver": _kind(
        "power_management ic", "gate driver", "gate treiber", "~gatetreiber"
    ),
    "isolator": _kind(
        "interface ic",
        "digital isolator",
        "isolator",
        "i2c isolator",
        "signal isolation device",
        "digital ~isolator",
    ),
    # Power
    "power_management": _kind(
        "ic",
        "power management",
        "power management ic",
        "pmic",
        "power ic",
        "integrated circuit power",
        "~energiemanagement",
        "~energieverwaltung",
        "~spannungsversorgung",
        "voltage reference",
        "~spannungsreferenz",
        "voltage supervisor",
        "supervisory circuit",
        "~ueberwachungsschaltung",
        "~leistungswaechter",
        "~leistungsfaktorkorrektur",
        "power factor correction",
        "lade ic",
        "hot swap",
        "load switch",
        "power switch ic",
        "battery management",
        "battery charger",
        "batterie management",
        "led driver",
        "led ~treiber",
        "led ~stromversorgung",
    ),
    "regulator": _kind(
        "power_management", "voltage regulator", "regulator", "~spannungsregler"
    ),
    "ldo": _kind(
        "regulator",
        "ldo",
        "ldo regulator",
        "ldo voltage regulator",
        "linear regulator",
        "linear voltage regulator",
        "low dropout regulator",
        "low drop out regulator",
        "linear ~spannungsregler",
        "ldo ~spannungsregler",
        "ldo spannung regulator",
        "~linearregler",
    ),
    "dcdc": _kind(
        "regulator",
        "dc converter",
        "dcdc converter",
        "dcdc",
        "buck",
        "boost",
        "switching regulator",
        "switching voltage regulator",
        "dc switching voltage regulator",
        "switching controller",
        "~schaltspannungsregler",
        "~schaltregler",
        "dc wandler",
    ),
    # Optoelectronics
    "optoelectronics": _kind("", "optoelectronic", "opto", "~optoelektronik"),
    "optocoupler": _kind(
        "optoelectronics ic",
        "optocoupler",
        "optoisolator",
        "photocoupler",
        "transistor output optocoupler",
        "transistor output optoisolator",
        "triac output optocoupler",
        "triac scr output optoisolator",
        "~optokoppler",
        "~photokoppler",
    ),
    "display": _kind(
        "optoelectronics", "display", "oled", "lcd", "oled display", "~anzeigen"
    ),
    # Connectors
    "connector": _kind(
        "",
        "connector",
        "~steckverbinder",
        "~stecker",
        "~buchse",
        "wire board connector",
        "ffc connector",
        "fpc connector",
        "ethernet connector",
        "memory connector",
        "power connector",
        "ic socket",
        "led connector",
    ),
    "battery_connector": _kind(
        "connector battery",
        "battery connector",
        "battery holder",
        "battery clip",
        "battery snap",
        "~batteriehalter",
    ),
    "header": _kind(
        "connector",
        "header",
        "pin header",
        "header connector",
        "header male pin",
        "header wire housing",
        "wire housing",
        "sockel ~kabelgehaeuse",
        "connector housing",
        "rectangular connector",
        "~stiftleiste",
        "~buchsenleiste",
    ),
    "usb_connector": _kind(
        "interface_connector", "usb connector", "usb ~stecker", "usb ~buchse"
    ),
    "interface_connector": _kind(
        "connector", "interface connector", "hdmi connector", "~schnittstelle ~stecker"
    ),
    "terminal_block": _kind(
        "connector",
        "terminal block",
        "terminal block connector",
        "terminal block wire board",
        "screw terminal",
        "~schraubklemme",
        "~anschlussklemme",
        "~klemmenblock",
    ),
    "rf_connector": _kind(
        "connector",
        "rf connector",
        "coaxial connector",
        "rf coaxial connector",
        "coax connector",
        "hf ~stecker",
        "~koaxial ~stecker",
        "~koaxialstecker",
    ),
    # Electromechanical
    "electromechanical": _kind("", "electromechanical", "~elektromechanik"),
    "switch": _kind(
        "electromechanical",
        "switch",
        "button",
        "~schalter",
        "taster",
        "~drucktaster",
        "~tastschalter",
    ),
    "relay": _kind(
        "electromechanical", "relay", "~relais", "solid state relay", "signal relay"
    ),
    "buzzer": _kind(
        "electromechanical",
        "buzzer",
        "speaker",
        "buzzer speaker",
        "piezo buzzer",
        "~summer",
        "~lautsprecher",
    ),
    "protection": _kind("", "circuit protection", "~schutzelement"),
    "fuse": _kind("protection", "fuse", "~sicherung"),
    "resettable_fuse": _kind(
        "fuse",
        "resettable fuse",
        "resettable fuse pptc",
        "ptc resettable fuse",
        "ptc fuse",
        "pptc",
        "circuit protection ptc",
    ),
    # Everything else
    "sensor": _kind(
        "",
        "sensor",
        "~sensor",
        "sensor module",
        "accelerometer",
        "gyroscope",
        "imu",
        "hall switch",
        "current sensor",
        "~beschleunigungsmesser",
    ),
    "optical_sensor": _kind(
        "optoelectronics|sensor",
        "photointerrupter",
        "photointerrupter transistor output",
        "optical interrupter",
        "photodiode",
        "phototransistor",
        "optical sensor",
        "~lichtschranke",
        "~fotodiode",
    ),
    "rf": _kind("", "rf", "wireless", "rf wireless"),
    "rf_ic": _kind(
        "rf ic", "rf transceiver ic", "rf transceiver", "rf amplifier", "rf ic"
    ),
    "wireless_module": _kind(
        "module rf",
        "wireless module",
        "wifi module",
        "lora module",
        "bluetooth module",
        "rf module",
        "rf transceiver module",
        "communication module",
        "iot module",
    ),
    "module": _kind("", "module", "~modul"),
    "antenna": _kind("rf", "antenna", "rf antenna", "~antenne"),
    "battery": _kind("", "battery", "accumulator", "batterie", "akku", "~knopfzelle"),
    "heatsink": _kind(
        "",
        "heatsink",
        "heat sink",
        "thermal interface",
        "~kuehlkoerper",
        "~thermisch ~schnittstelle",
    ),
    "fan": _kind("", "fan", "~luefter"),
    "motor": _kind("electromechanical", "motor", "~elektromotor"),
}

# Different ways to write the same, also for words that do not name a kind.
# They are replaced in this order, before the text is split into words.
SAME: List[Tuple[str, str]] = [
    ("ics", "ic"),
    ("aluminium", "aluminum"),
    ("surface mounted", "smd"),
    ("surface mount", "smd"),
    ("smt", "smd"),
    ("aufbaumontage", "smd"),
    ("oberflaechenmontage", "smd"),
    ("through hole", "tht"),
    ("thru hole", "tht"),
    ("leaded", "tht"),
    ("durchsteckmontage", "tht"),
    ("bedrahtet", "tht"),
    ("wi fi", "wifi"),
    ("rs 485", "rs485"),
    ("rs 422", "rs422"),
    ("rs 232", "rs232"),
    ("i o", "io"),
    ("z diode", "zenerdiode"),
    ("z dioden", "zenerdiode"),
    ("op amps", "opamp"),
    ("op amp", "opamp"),
    ("operational amplifiers", "opamp"),
    ("photovoltaic output", "output"),
    ("non resettable", "disposable"),
]

# These hold all sorts of kinds, so a category below them can be about anything
GROUPS = {"discrete", "electromechanical", "ic", "optoelectronics"}

# Words that say nothing about the part
IGNORED = set("""
    a and as at by die for from in misc not of on or other others per the to und u
    various with single general sonstige diverse standalone
    """.split())
