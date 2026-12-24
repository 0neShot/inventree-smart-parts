# ⚡ SmartParts for InvenTree

[![PyPI](https://img.shields.io/pypi/v/inventree-smart-parts)](https://pypi.org/project/inventree-smart-parts/)
[![CI](https://github.com/0neShot/inventree-smart-parts/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0neShot/inventree-smart-parts/actions/workflows/ci.yml)
[![InvenTree 1.6 and 1.7](https://img.shields.io/badge/InvenTree-1.6%20%7C%201.7-brightgreen)](#compatibility)
[![Python 3.12 or newer](https://img.shields.io/badge/python-%E2%89%A5%203.12-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](https://github.com/0neShot/inventree-smart-parts/blob/main/LICENSE)

Scan the label on a bag, enter an MPN or choose a BOM. SmartParts creates the parts in [InvenTree](https://inventree.org/) with category, parameters, datasheet, image and supplier parts from **Mouser, DigiKey, LCSC, element14 / Farnell and TME**.

![Scanning a label, importing a part and importing a BOM](https://raw.githubusercontent.com/0neShot/inventree-smart-parts/main/docs/images/demo.gif)

> ⚠️ **The next release, 1.3, has breaking changes.** Much of the code was refactored, the old pages and PureScan are gone, and it needs InvenTree 1.6. Read [what changes](https://github.com/0neShot/inventree-smart-parts/blob/main/CHANGELOG.md#breaking-changes) before you update. This README describes 1.3.

## What it does

* **Scan anywhere:** book bags, receive orders and create parts with a barcode scanner, on every page and without clicking.
* **Import parts** in InvenTree's own dialog, from all distributors at once.
* **Import a BOM** from Altium or another program. Missing parts are created.
* **Order:** see which parts of a board cannot be ordered yet, and add their suppliers. Sponsors and other direct suppliers too.
* **Uniform data:** `4k7` and `4700 Ω` both become `4.7 kΩ`, and SmartParts learns from your corrections.
* **AI assistants** can do most of this through [MCP](https://github.com/0neShot/inventree-smart-parts/wiki/Language-Models), with the rights of their user.

If something is not certain, you are asked. Nothing is guessed.

## Installation

1. In InvenTree, open **Admin Center**, **Plugins**, **Install Plugin** and enter `inventree-smart-parts`.
2. Restart the server and the worker, and turn on **SmartParts**.
3. Allow plugins the URL, interface and event integration in the settings, and restart again.
4. Enter the keys of your distributors. LCSC needs none.

[Step by step](https://github.com/0neShot/inventree-smart-parts/wiki/Installation) · [Settings and keys](https://github.com/0neShot/inventree-smart-parts/wiki/Configuration) · [Scanner setup](https://github.com/0neShot/inventree-smart-parts/wiki/Scanner-Setup) · [All of the wiki](https://github.com/0neShot/inventree-smart-parts/wiki)

## Compatibility

| SmartParts | InvenTree | Python |
| :--- | :--- | :--- |
| **1.3** (next) | ![1.6: tested](https://img.shields.io/badge/1.6-tested-brightgreen) ![1.7: tested](https://img.shields.io/badge/1.7-tested-brightgreen) ![older: not supported](https://img.shields.io/badge/older-not%20supported-red) | 3.12 or newer |
| **1.2** | ![0.15 or newer: not tested automatically](https://img.shields.io/badge/%E2%89%A5%200.15-not%20tested%20automatically-lightgrey) | 3.9 or newer |

Every change is tested with InvenTree 1.6.0 and the newest stable version. The development version is tested as well, as an early warning.

## Why I built this

When I started, there was no up-to-date plugin that could import parts from Mouser, DigiKey and others through InvenTree's `SupplierMixin` and that was cleanly integrated into the UI. I also wanted to simply scan the labels (DataMatrix, Aztec, …) with my barcode scanner, and get everything done without clicking, if possible.

And why InvenTree? In my Formula Student team, everything used to run on Excel. I can't recommend it.

My team has been using SmartParts for five months now, and things already work much better. Version 1.3 is the next step: better integrated into InvenTree's UI, and scanning from anywhere.

*0neShot, StarkStrom Augsburg e.V.*

## Contributing

Ideas, bugs and labels that are not read are welcome as an [issue](https://github.com/0neShot/inventree-smart-parts/issues). For code, see [CONTRIBUTING](https://github.com/0neShot/inventree-smart-parts/blob/main/CONTRIBUTING.md) and the [REST API](https://github.com/0neShot/inventree-smart-parts/wiki/API-Reference).
