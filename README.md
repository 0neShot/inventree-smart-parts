# ⚡ SmartParts — Intelligent InvenTree Plugin

[![Python Support](https://img.shields.io/badge/python-%E2%89%A5%203.12-blue.svg)](https://www.python.org/)
[![InvenTree Support](https://img.shields.io/badge/InvenTree-%E2%89%A5%201.6-green.svg)](https://inventree.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/0neShot/inventree-smart-parts/blob/main/LICENSE)

SmartParts fills [InvenTree](https://inventree.org/) with electronic components. Give it an MPN, a BOM or the label on a bag, and it creates the part with category, parameters, datasheet, image and supplier parts from **Mouser, DigiKey, LCSC, element14 / Farnell and TME**.

![Dashboard](https://raw.githubusercontent.com/wiki/0neShot/inventree-smart-parts/images/SmartParts-dashboard-view.png)

---

## 📌 What it does

| Task | Where in InvenTree |
| :--- | :--- |
| **Create a part** from all distributors at once | **Import from Supplier** in the list of parts, or the SmartParts page |
| **Complete parts** that you import from a file | in the background, if the setting "Complete New Parts" is on |
| **Import a BOM** from Altium or another program and create the missing parts | tab **Import BOM** of an assembly |
| **Find parts that cannot be ordered yet** and add their supplier parts | tab **Order Check** of an assembly |
| **Order from the manufacturer itself**, for example a sponsor | tab **Direct Supplier** of a manufacturer |
| **Scan labels** of distributors with a hardware scanner | no click into a field needed, see below |
| **Book stock only with a scanner** | the PureScan terminal |
| **Let a language model do it** | through MCP, see below |

It always works in the same way:

* **Nothing is guessed.** Only an exact MPN or order number is used. If a part or a category is not certain, you choose.
* **Uniform values.** `4k7`, `4.7 kohm` and `4700 Ω` all become `4.7 kΩ`. A part only gets the parameters that its category in InvenTree asks for.
* **It learns.** If you correct a category or map a parameter, the next parts follow.
* **No duplicates.** An existing part is recognised by its MPN.
* **Traceable.** Recent Activity shows who did what, and whether in the browser, by API, in a batch or through MCP. Everyone can only do what their roles in InvenTree allow.

The [wiki](https://github.com/0neShot/inventree-smart-parts/wiki) explains each task step by step.

---

## 🛠️ Installation

You need InvenTree 1.6 or newer with its background worker.

1. In InvenTree, open the **Admin Center**, then **Plugins**, and choose **Install Plugin**. Enter the package name `inventree-smart-parts`.
2. Restart the server and the worker, and turn on **SmartParts** in the list of plugins.
3. Turn on these InvenTree settings for plugins, then restart once more:
   * **Enable URL integration** and **Enable interface integration**, for the pages and tabs
   * **Enable event integration**, so that SmartParts learns from corrections and completes new parts
4. Enter the keys of your distributors in the settings of the plugin. LCSC needs none. **Status and Tests** on the SmartParts page has a **Test** button for each.

This text describes the current state of the `main` branch. What is not released yet is listed at the top of the [changelog](https://github.com/0neShot/inventree-smart-parts/blob/main/CHANGELOG.md). To try it before the release, enter `git+https://github.com/0neShot/inventree-smart-parts.git` as the source URL as well.

More: [installation](https://github.com/0neShot/inventree-smart-parts/wiki/Installation), [all settings and how to get the keys](https://github.com/0neShot/inventree-smart-parts/wiki/Configuration).

---

## 🎯 PureScan Terminal

A full-screen page for a workstation with a scanner and no keyboard. Scan an action from the printed command sheet, then the item, then a quantity or a location:

![PureScan terminal](https://raw.githubusercontent.com/wiki/0neShot/inventree-smart-parts/images/PureScan-terminal-view.png)

Stock can be moved, added, removed and counted, and the last action can be undone. See [PureScan Terminal](https://github.com/0neShot/inventree-smart-parts/wiki/PureScan-Terminal).

---

## 🏷️ Hardware Barcode Scanner Integration

SmartParts contains a robust Keyboard Wedge parsing pipeline designed to interpret high-density DataMatrix labels used by wholesale suppliers:

* **GS character handling:** Translates raw hardware keyboard wedge streams containing non-printable **GS (Group Separator, ASCII 29)** characters.
* **Intelligent Splitting:** Splits multi-field DataMatrix codes containing Supplier PN, Manufacturer PN (MPN), Lot Code, Date Code, and exact packaging quantities in a single trigger pull.
* **Scan anywhere:** On every page of InvenTree, codes of InvenTree and bags that are already booked open directly.
* **Menu for everything else:** A menu fills the screen with the choices for this bag: receive it on an open order, add it to existing stock, book it as new stock, or create the part first. Each choice has a QR code, and scanning it does the same as clicking it. Nothing is booked before you choose, and printing a label is a switch in the menu.
* **Your language:** The menu is in German or English, as set in InvenTree.

---

## 🤖 Language Models (MCP)

With the plugin [inventree-mcp](https://github.com/inventree/inventree-mcp), a language model such as Claude can work with SmartParts:

1. Install `inventree-mcp` like any other plugin, turn it on and restart the server. SmartParts adds its tools by itself.
2. Turn off its setting **Read Only** if the model may also create something. Without that, it can only search and check.
3. Create an API token for each user and connect the client to `https://<your-server>/plugin/inventree-mcp/mcp/`, as the README of inventree-mcp describes.

| Tool | What it does |
| :--- | :--- |
| `smartparts_find_part` | Searches the distributors and shows what an import would create |
| `smartparts_import_part` | Creates that part. Needs the code from `smartparts_find_part` |
| `smartparts_check_part` | Finds missing parameters, wrong units, duplicates and missing suppliers of a part |
| `smartparts_check_categories`, `smartparts_correct_category` | Finds distributor categories that are mapped wrong or not for certain, corrects the mapping and moves parts |
| `smartparts_get_mapping_list`, `smartparts_change_mapping_list` | Shows the learned categories, synonyms, parameter names and unknown parameters, and adds, changes or removes an entry. Only for administrators |
| `smartparts_receive_stock` | Books new stock at a location |
| `smartparts_check_bom`, `smartparts_complete_bom` | Which parts of an assembly cannot be ordered, and adds those of direct suppliers |
| `smartparts_read_bom`, `smartparts_create_bom_parts`, `smartparts_get_job`, `smartparts_write_bom` | Reads a BOM file, creates the missing parts and adds the lines to the assembly. A line in doubt is never written, but named |
| `smartparts_find_offers`, `smartparts_add_offers` | Searches order numbers for a part and adds the chosen ones |
| `smartparts_list_direct_suppliers`, `smartparts_set_direct_supplier` | Manufacturers that sell their parts themselves |
| `smartparts_start_value_check`, `smartparts_get_value_check` | Lists values that SmartParts 1.2.0 and older saved without their unit. Changes nothing |

A tool can do what the roles of the user allow, and nothing more. Every call is in **Recent Activity** with the user and "MCP".

---

## 🔧 For programs and developers

* [REST API](https://github.com/0neShot/inventree-smart-parts/wiki/API-Reference): everything above is also available with an API token.
* [Contributing](https://github.com/0neShot/inventree-smart-parts/blob/main/CONTRIBUTING.md): a local InvenTree with one command, tests, and how to add a label format.

---

*Developed with passion by **0neShot** / StarkStrom Augsburg e.V., for the parts of our Formula Student team.*
*Powered by [InvenTree](https://inventree.org/)*
