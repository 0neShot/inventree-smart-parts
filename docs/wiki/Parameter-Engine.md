# Parameters

Each distributor names and writes values in its own way. SmartParts makes them uniform, so that you can search and compare.

## Which parameters a part gets

A part only gets the parameters that its **category** asks for:

1. Create the parameter templates in InvenTree, for example "Capacitance" with the unit `F`.
2. Add them to a category. Categories below it get them too.
3. Every part that is created in this category gets their values.

If a category has no templates, its parts get no parameters. What was left out is shown in the editor and in the answers of the API.

To get everything that the distributors have, turn off `LIMIT_PARAMETERS_TO_CATEGORY`. Most parts then have dozens of parameters.

## Names

"Voltage - Rated" and "Rated Voltage" are the same. SmartParts knows about 500 names of common parameters. Others appear under **Unknown parameters** in the [lists of the plugin](Configuration#lists-that-smartparts-learns). There an administrator can

* **map** a name to one of your templates, or
* **ignore** it, and it is never imported again.

Both apply to all later parts.

## Values

| From a distributor | In InvenTree |
| :--- | :--- |
| `0.00001 F`, `10uF` | `10 µF` |
| `0.1uF` | `100 nF` |
| `4k7`, `4.7 kohm` | `4.7 kΩ` |
| `2R2` | `2.2 Ω` |

Values without a meaning, such as `-` or `N/A`, are left out.

The unit is saved with the value, unless it is the unit of the template. InvenTree converts it, so a search for 0.1 µF also finds 100 nF.

Version 1.2.0 and older saved only the number. See [how to find such values](Troubleshooting#values-from-version-120-or-older).

## If distributors differ

The first distributor in `API_PRIORITY` that has a value counts. Prices, stock and order numbers are kept for each distributor.
