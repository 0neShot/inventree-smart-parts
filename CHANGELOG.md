# Changelog

All notable changes to SmartParts are documented in this file.

<!-- towncrier release notes start -->

## [1.3.0] — 2026-12-27

### Breaking changes

Much of the code was refactored, and most of what SmartParts did on pages of its own is now part of InvenTree's UI. Read this before you update from 1.2.0 or older.

**Before you update**
- InvenTree 1.6 and Python 3.12 are required. Until now it was InvenTree 0.15 and Python 3.9.
- InvenTree's background worker has to run, and "Enable event integration" should be on.

**What is gone, and what to use now**

| Until 1.2.0 | From 1.3 |
| :--- | :--- |
| Search page with the editor, tab "Smart Parts" | "Import from Supplier" in InvenTree, or scan the label |
| Batch page | "Import from File" with the setting "Complete New Parts", or the tab "Import BOM" of an assembly |
| PureScan terminal | Scan on any page. InvenTree itself moves, adds, removes and counts stock. There is no undo any more |
| Dashboard, settings page and log | "SmartParts" under "Plugin Provided", in the Admin Center or the System Overview |
| Parameter Dashboard, and the mapping lists in the plugin settings | The same page in the Admin Center, only for administrators. Existing entries are kept |

**For scripts**
- Removed: `search/`, `create/`, `batch/` except `batch/status/`, `purescan/`, `api/purescan/`, `api/search/`, `api/part/`, `api/stock/`, `api/label/` and `api/settings/`. Use `api/v1/import/`, `api/v1/receive-stock/` and `api/v1/mapping-lists/`.
- `api/v1/import/` only uses an exact MPN or order number, otherwise it returns `candidates` and creates nothing. A part that exists is not created again: the action is `skipped`, or `updated` with `update_existing`.
- Booking stock needs a location, or a default one of the part or its category.
- The roles of InvenTree apply, for example "part view" for reading. The user of the API token needs them.
- Code that imports modules of the plugin may have to be adapted.

**Check your data:** 1.2.0 and older saved values without their unit, such as 100 µF instead of 100 nF. The update does not correct them, but SmartParts can [find them](https://github.com/0neShot/inventree-smart-parts/wiki/Troubleshooting#values-from-version-120-or-older).

### Added
- The category mapping can be checked and corrected through inventree-mcp. A list shows which distributor categories are not certain and which parts are in another category than the mapping says. A correction is used for the next imports, and moves parts with their parameters if asked. Also as `api/v1/category-mapping/`. (#74)
- InvenTree's app can receive a distributor's label on a purchase order, with quantity and batch. The label is linked to the stock item, so the next scan finds the bag. (#76)
- Scanning a label on any page of InvenTree opens a menu that fills the screen and shows what can be done with the bag: receive it on an open order (also partly, or with the rest as free stock), add it to existing stock, book it as new stock, or create the part and book it. Every choice has a QR code, and scanning it does the same as clicking it. Scanning a shelf sets the location. Nothing is booked before the choice, and the label is printed only if that is switched on in the menu. Codes of InvenTree and bags that are already booked open directly, also those that were added to existing stock. The menu is in German or English, as set in InvenTree. (#76)
- Values that SmartParts 1.2.0 and older saved without their unit, such as 100 µF instead of 100 nF, can be found: `api/v1/value-check/` compares them with the distributors in the background and lists the wrong ones, also as a CSV file or through inventree-mcp. No part is changed. (#80)
- The SmartParts page and the API settings show how many requests are left at each distributor, counted by SmartParts or as reported by DigiKey. Recent Activity has a warning when less than a tenth is left and when the daily limit is reached. The limits can be changed in the settings. Also as `api/requests/`. (#92)
- A part with the same MPN as one from another manufacturer can be created as a separate part. The import dialog, the scan menu and the BOM import name the other part and ask first, programs and language models send `separate_part`. (#93)
- "API Settings" is now "Status and Tests" and says what is missing, for example that "Enable event integration" is off or that the background worker does not run. The tests for the distributors and the scanner stay open to every user. Language models can read and change the lists through MCP as well, also only for administrators. (#94)
- "Direct Suppliers" under "Purchasing" lists all companies that sell their parts themselves, for example sponsors. They are added and removed there, also those that are not in InvenTree yet. An added company can be chosen in a purchase order, and all its parts can be ordered. A company that only was a supplier because of this is no longer offered for new orders after it is removed. Language models can create one with `smartparts_add_direct_supplier`. (#106)
- Two companies that are the same, such as "Wuerth" and "Würth", can be merged on the page "Direct Suppliers". A preview shows what moves and which company stays. Parts, orders, stock and contacts move, and a part that both companies have becomes one. The other company is set inactive, and later imports with its name use the one that stays. Language models can do it with `smartparts_preview_company_merge` and `smartparts_merge_companies`. (#108)
- The new setting "Complete New Parts" completes parts from InvenTree's "Import from File" in the background: manufacturer, supplier parts, parameters, image and, if there is none, the category. It is off by default and applies to every new part that SmartParts did not create. Only a name or IPN that is exactly an MPN of one manufacturer is used. Existing values are kept, and parts that were left alone are listed in Recent Activity with the reason. Needs "Enable event integration". (#60)
- A BOM can be imported through inventree-mcp as well: the model reads the file and shows each line, creates the missing parts, and adds the lines to the assembly. A line in doubt is never written, but named in the answer. (#72)
- Language models can use SmartParts through the plugin [inventree-mcp](https://github.com/inventree/inventree-mcp): look up and import a part, check an existing one, receive stock, and make a BOM orderable. An import needs the code of a lookup, and a category that is not certain has to be chosen first. Every call is in Recent Activity with its user. The same as an API: `api/v1/part-lookup/`, `part-import/`, `part-check/` and `receive-stock/`. (#70)
- "Import BOM" on the page of an assembly reads a BOM from Altium or another program (.csv or .xlsx), creates the parts that are missing from the distributors, and opens InvenTree's own importer with the prepared rows. Lines without a clear part are shown there and never guessed or left out. Before that, every line shows what was read. Columns can be chosen and lines corrected, and a line whose MPN is not certain says why. Importing a BOM again adds only what is new, and updates changed amounts and designators. Also as `api/v1/bom-import/`. (#59)
- When a part is moved to another category in InvenTree, it gets the parameters of that category with the distributor's values, or else the category's default. This is meant above all for parts that were imported into the default category. Parameters that only the previous category asked for are removed, so a wrong category leaves nothing behind. Values that you entered or changed are kept. Parts that SmartParts created earlier without parameters are looked up once. Needs "Enable event integration". (#68)
- "All distributors" in InvenTree's import dialog searches every distributor at once and creates the supplier parts of all that have the part. (#57)
- InvenTree's import dialog shows the category that SmartParts found on each hit and fills it in, before anything is imported. Any other choice is kept and learned for the next parts. The mapping is also learned when an imported part is moved to another category in InvenTree; that needs "Enable event integration". (#58)
- InvenTree's own dialog "Import from Supplier" searches the distributors that are enabled and have their keys, and shows all hits instead of only the best one. It creates a new part, or adds manufacturer and supplier part to an existing one from its supplier tab. (#42)
- Order Check on the page of an assembly lists the parts of the BOM and its sub-assemblies that cannot be ordered yet, and why. Parts of direct suppliers are added with one click. For the others SmartParts searches the distributors and adds supplier parts with their real order numbers. Also as `api/v1/bom-check/` and `api/v1/find-suppliers/`. (#41)
- Recent Activity and the activity log show who did something and how: in the browser, with an API token, in a batch or through inventree-mcp. The log can be filtered by user, and also has the parts of a batch, stock and labels from the API, supplier parts from direct suppliers and the Order Check, and changed mapping lists. (#43)
- Direct suppliers: for a manufacturer that sells its parts itself, such as a sponsor, SmartParts creates the supplier parts with the MPN as SKU, so that they can be ordered. Turn it on under "Direct Supplier" on the company page, which shows first what is missing. New manufacturer parts follow automatically; for those added outside SmartParts, "Enable event integration" has to be on in InvenTree. Also as `api/v1/direct-suppliers/`. (#40)
- LCSC and TME QR codes and MAT labels (VDA 4992, for example from WIMA) are read. (#13)
- When a code contains no MPN, SmartParts asks for it and keeps the quantity and batch. Vishay reel labels are read this way. (#20)
- Everything SmartParts creates records the current user, also from a batch or the API: parts, assemblies, parameters, datasheets and stock. New parts get a note "Created with SmartParts by <name>". (#37)
- Local InvenTree for development, unit and integration tests, and CI against several InvenTree versions.

### Changed
- A batch or a program that updates existing parts leaves a part with the same MPN from another manufacturer alone. Before, it got the data of the other manufacturer. (#93)
- Learned categories, synonyms and names of parameters are now on a page of their own in InvenTree's Admin Center, under "Plugin Provided", and only administrators can read and change them. Each entry is saved on its own, so nothing is lost that SmartParts learned in the meantime. Learned categories are grouped by your own, and those whose category does not exist any more come first. Long lists have pages. The "Parameter Dashboard" is gone, and scripts use `api/v1/mapping-lists/` instead of `api/settings/`. (#94)
- The search page with the editor, the batch page and the tab "Smart Parts" on parts and categories are removed, because InvenTree itself now offers the same: "Import from Supplier" for one part, "Import from File" with "Complete New Parts" for a list, the tab "Import BOM" for a board, and a scan for a bag. The SmartParts page shows the state of the distributors, the recent activity and where parts are created. Scanning a label there opens the scan menu. The addresses that only these pages used are gone too: `search/`, `create/`, `batch/` except `batch/status/`, `api/search/`, `api/part/`, `api/stock/` and `api/label/`. Programs use `api/v1/import/` and `api/v1/receive-stock/`. (#95)
- The PureScan terminal is removed, with its command sheet and the routes `purescan/` and `api/purescan/`. InvenTree itself moves, adds, removes and counts stock after a scan, and the scan menu books bags. There is no undo any more: the history of the stock item shows what to book back. (#99)
- SmartParts has no pages of its own any more. Status, requests left, connection tests, activity log and scanner test are in InvenTree under "Plugin Provided": for administrators in the Admin Center, for everyone else in the System Overview. The log has pages, also in the API: `api/logs/?limit=15&offset=15`. `/plugin/smartparts/` and the widget on the dashboard lead there. (#101)
- The sections "Distributors" and "Recent activity" on the page of SmartParts can be folded like the others. The log is closed at first and loaded when it is opened. (#105)
- Searches are faster: all distributors are asked at the same time, and a batch already searches the next rows while a row is saved. SmartParts keeps to the limits of the distributors. Mouser allows 30 requests per minute, so with Mouser a long batch takes about 3 seconds per new part. (#65)
- The category is found by the kind of part instead of by similar words, in English and German. It is tested with 489 categories of the distributors and three different category trees, see `tests/categories.json`. If two categories fit equally well, SmartParts no longer picks one: the import dialog names both and leaves the field to you, the import API returns them as `candidates`, and a batch uses the default category and names them in the result. (#15)
- Batch imports need InvenTree's background worker. Without it they wait. (#54)
- Only an exact MPN or order number is used directly. A search for `TFCR` took the first part that contains the text, such as S29GL256P90TFCR10. Now the import API returns them as `candidates` and creates nothing, and a batch marks the row as failed and names them. (#53)
- The default stock label template and the label printer plugin are chosen from a list in the settings instead of entered as an ID and a slug. (#46)
- The activity log is stored next to InvenTree's configuration, so it survives plugin updates. It is kept for `LOG_RETENTION_DAYS`, by default a year, instead of 500 entries. Only administrators can clear it, which is logged. (#43)
- All labels are read on the server, with one small module per label format. (#13)
- Category synonyms, learned mappings and unknown parameters are no longer plugin settings, so the settings page stays short. Edit them on the SmartParts pages. Existing entries are kept. (#25)
- SmartParts now requires InvenTree 1.6 and Python 3.12.
- The import API no longer creates a part that already exists. Without `update_existing` it answers with the action `skipped` and the existing part. (#29)
- Reading data through SmartParts needs the same roles as in InvenTree, for example "part view". Updating a part needs "part change" and booking stock "stock add". Media files need a login. Other websites cannot send requests for a user who is logged in; scripts use an API token as before.
- Distributor keys are hidden in InvenTree's settings API.

### Fixed
- Files and requests are checked more strictly: an uploaded file that is not an image or a PDF is always downloaded and never opened as a page, a browser that is logged in always needs the CSRF token, and texts in the CSV file of the value check are never run as a formula. (#112)
- SmartParts no longer writes a warning about `INVENTREE_DOWNLOAD_FROM_URL_USER_AGENT` to the log at every start. InvenTree does not have this setting. (#113)
- A part no longer keeps an image that does not work. An image is checked before it is saved, and if it is broken, an SVG or blocked, SmartParts takes the one of the next distributor. (#113)
- Importing a distributor into a part works if one of its manufacturer parts has no manufacturer. (#114)
- BOM files with the line ends of older Mac programs can be read. Very long cells, impossible amounts such as `1E9999999` and API requests without a usable MPN no longer end in a server error. (#114)
- Categories named "Analog-Digital-Wandler", "Analog-Digital-Umsetzer" or "Analog-Digital Converters" are found for ADCs, and the same names the other way round for DACs. (#78)
- Offers are only merged if they are from the same manufacturer. An MPN such as 1N4148 is used by several, and a part got the order numbers of all of them. If the distributors name different manufacturers, you choose one, and a batch says which there are. A BOM import and a batch use the manufacturer from the file. (#83)
- InvenTree's import dialog fills in the parameters of the category also if the distributor uses another name, such as "Voltage Rating" for "Rated Voltage". Until now they stayed empty, although the values were listed below. (#84)
- Empty parameters are filled in when a new part is completed or a part is moved. InvenTree adds the parameters of the category without a value, and SmartParts kept them empty. (#85)
- "±10%" is saved as 10 % and "0.1W, 1/10W" as 100 mW if the parameter template has a unit. InvenTree refused such texts in the import dialog, and could not filter by them. Without a unit the text stays as it is. (#86)
- A product image that loads slowly no longer blocks the imports of other users. (#87)
- Recent Activity names the user who moved a part, for the learned category and for the parameters. This needs InvenTree 1.7. (#88)
- An import uses an existing company such as "Würth Elektronik" if the distributor spells it "WURTH ELECTRONICS", instead of creating a second one. (#89)
- An import into an existing part, such as "Complete New Parts", keeps what someone else changes on the part meanwhile. (#91)
- A search at the daily limit of a distributor ends at once and says when it can go on. Before, it could hang for hours. (#92)
- The tabs of SmartParts have their icons. (#94)
- The scanner test sees the separators of a label. Before, its field dropped them, and the test warned about scanners that work. (#101)
- A part is created even if a distributor sends an address that InvenTree refuses, for example of the datasheet. SmartParts repairs it, takes the datasheet of another distributor, or leaves the link out. Before, it said "Enter a valid URL" and nothing was created. (#103)
- An error at element14, such as a wrong key, is shown instead of "no result". (#65)
- Parts from element14 get a category. The API sends none, so it is read from the product name. (#15)
- "Auto-create Suppliers" also decides about the suppliers of an imported part. Until now "Auto-create Manufacturers" decided about both. If a company is missing, the result says which one. (#52)
- New and renamed categories are found without a restart. (#58)
- "Print on receive" prints a label without any label settings: with the first stock item template, on the printer you used last. Without a printer, the PDF can be opened from the result. If no label can be printed, the reason is shown. (#46)
- A batch also asks element14 and TME, and says which distributor failed if nothing was found. API, batch and connection test now use the same search. (#49)
- A batch import runs to its end, also when InvenTree is restarted in between. It runs in InvenTree's background worker instead of the web server. (#54)
- Stock always goes to the chosen location, otherwise to the default of the part or its category. If there is none, or the location does not exist, SmartParts asks for one before anything is created. Scripts that book stock without a location get an error in this case. (#38)
- A part is never created twice. The server checks before every creation, no matter what the user may see, and names the existing part. The same goes for an assembly with the same name and revision. (#39)
- API tokens work with `api/v1/`. (#35)
- InvenTree's own scan finds parts through SmartParts. (#35)
- Texts from distributors and log entries are never run as HTML.
- Mouser, element14 and TME give no result instead of a different part when nothing matches the search. Results are only merged if the sources found the same part. (#32)
- Mouser prices such as 1.234,56 € are read correctly. (#33)
- Parameters keep their unit. 100 nF became 100 F when the parameter template is in F. Parts that were imported before are not corrected. (#28)
- "10k" and "10M" are read as resistance instead of kelvin and metres, "4m7" as milliohm, and "10 nC", "50 mS" and "2000h" are left as they are. (#28)
- An update by batch or API adds missing parameters and no longer replaces existing values or the image. (#30)
- Duplicates are also found by part name, without the packaging suffix on either side, and in a batch by the MPN that a supplier number stands for. Different parts such as LM358DR and LM358-TR are no longer mixed up. (#29)
- MPN, description, image, package and category are read from DigiKey again. The searched text was shown as the MPN, even if DigiKey had found another part. (#27)
- Farnell, Newark and element14 prices have the currency of the store. They were always marked as GBP. (#6)
- DigiKey prices are requested in InvenTree's default currency. They were always in USD. (#6)
- LCSC finds parts again, by MPN and by LCSC number. If LCSC changes its search, this is shown as an error instead of "no result". (#1)
- MPNs that start with P or Q keep their first letter when a barcode contains only the MPN. (#22)
- DigiKey labels are read correctly when the scanner sends no control characters. If a quantity is unclear, it stays empty. (#12)
- The MPN comes from the MPN field of a label, not from your own reference. (#12)
- Scanners that type control characters as Ctrl+] are understood, also with a German keyboard layout. (#12)
- Labels scanned with a scanner set to German on a German Mac are read correctly. (#12)
- InvenTree's JSON codes also work with a scanner set to German on a German Mac. (#13)
- Long labels are recognised as a scan when the scanner types slowly, for example over Bluetooth. (#12)
- A long label is also read when the scanner sends no Enter after it. (#12)
- In Firefox, a `/` in a label no longer opens the quick find, which swallowed the rest of the scan. (#12)
- The SmartParts pages open again in InvenTree's development version, which no longer has `plugin.registry`.
- Mapping lists longer than 2000 characters are saved. On PostgreSQL, new entries got lost and an import could fail. (#25)

## [1.2.0] — 2026-09-09

### Added
- **Category Parameter Whitelist & Inheritance Engine (`LIMIT_PARAMETERS_TO_CATEGORY`)**:
  - Gated incoming distributor parameters to valid InvenTree `ParameterTemplate` definitions in the chosen category.
  - Recursive ancestor category template inheritance (from leaf up to root).
  - Child-over-parent precedence (deepest leaf definition takes priority over parent categories).
  - Structural category rejection with atomic transaction rollback (`structural=True` rejected with HTTP 400).
  - Dropped parameter audit trail (`dropped_parameters`) in dry-run previews, full API responses, and Live Editor UI.
- **SI Unit Normalization & Engineering Shorthand**:
  - Canonical normalization for capacitance, resistance, inductance, voltage, current, power, frequency, and temperature.
  - Engineering shorthand parser (e.g. `4k7` $\rightarrow$ `4.7 kΩ`, `2R2` $\rightarrow$ `2.2 Ω`, `1M0` $\rightarrow$ `1.0 MΩ`).
  - Multiplier scaling into standard engineering $[1, 1000)$ range and sentinel empty value stripping (`-`, `N/A`, `unknown`, `tbd`).
- **Global Hardware Barcode Scanner Wedge (`scanner_global.js`)**:
  - Universal capture-phase keystroke listener for USB/Bluetooth HID scanners (<50ms inter-key duration, $\ge 80\%$ fast transitions, $\ge 4$ characters).
  - Active input element value restoration to prevent high-speed keystrokes from corrupting focused text fields.
  - Native InvenTree QR & DataMatrix barcode discrimination: routes directly to stock locations, stock items, internal parts, purchase orders, build orders, sales orders, return orders, and supplier parts without import prompts.
  - Context-aware modal suppression on SmartParts UI (`isSmartPartsActive()`): scans on dashboard or embedded panels suppress global modals and auto-forward directly to panel search.
  - Clean coexistence with dedicated PureScan kiosk terminal.
- **Token-Authenticated REST API**:
  - Single-shot import endpoint (`POST /plugin/smartparts/api/v1/import/`) with token authentication (`Authorization: Token <key>`).
  - Barcode classification endpoint (`POST /plugin/smartparts/api/barcode/lookup/`).
  - Category parameter whitelist endpoint (`GET/POST /plugin/smartparts/api/category/parameters/`).
  - Raw distributor diagnostic endpoint (`POST /plugin/smartparts/api/v1/raw-lookup/`).
- **Official Documentation Wiki**:
  - Comprehensive documentation covering hardware barcode scanner configuration, parameter engine inheritance rules, and REST API reference in `./wiki/`.

## [1.1.1] — 2026-08-10

### Fixed
- **PureScan Barcode Format Support**: Resolved issue where PureScan terminal only accepted JSON format barcodes and rejected InvenTree default shortcode QR codes (`INV-SI722`, `INV-SL5`, `INV-PA42`) and linked barcodes. Updated both backend (`purescan_resolve_barcode`) and frontend JS (`_parseInvenTreeBarcode`) parsers to natively handle shortcode, JSON, key=value, and custom linked barcodes.

## [1.1.0] — 2026-05-31

### Added
- **Dedicated Parameter Normalization Dashboard**: Built a separate Django View and HTML Template specifically for the Parameter Normalization Dashboard, moving management cleanly out of cramped plugin settings.
- **Permanent Ignore Filter Heuristics**: Added permanent ignore dropdown support. Ignored parameters are saved with `is_ignored = True` and silently dropped during the data merge phase in `data_merger.py` (and Creator safeguards).
- **Autocomplete Dynamic Dropdowns**: Integrated autocomplete inputs for Canonical Values utilizing the database-backed `ParameterTemplate` options combined with hardcoded canonical electronic maps.
- **TME.eu API Client**: Secure, HMAC-SHA1 signed API integration to retrieve TME pricing, stock, and parameters.
- **element14 / Farnell API Client**: regional storefront selection with fallback lookup capabilities.
- **Regex-Based Parameter Sanitization**: String pre-processing filter to strip punctuation (hyphens, underscores, brackets, parentheses, slashes) and normalize whitespaces for robust canonical matches.
- **"Catch & Learn" Parameter Map UI**: Interactive Dashboard interface to track unknown parameters returned from APIs and map them dynamically.
- **GS character Wedge Handling**: Parser support for high-density DataMatrix barcodes containing non-printable GS (ASCII 29) group separator characters from hardware keyboard wedge scanners.
- **CI/CD Integration**: Configured GitHub Actions workflows for automated PEP 8 lints (`flake8`), `black` code styling checks, and full normalizer test execution.

### Changed
- **Parameter Normalization Expansion**: Expanded standard `PARAMETER_MAP` to cover 100+ common electronic, mechanical, and semiconductor units with SI scaling (e.g. converting `0.00001 F` -> `10 µF`).
- **Codebase Sanitization & Formatting**: Reformatted the entire Python codebase (22 modules) using the `black` formatter to strictly conform to PEP 8.
- **Documentation Overhaul**: Rewrote the entire `README.md` to showcase the new multi-source features, parameter mapping architecture, PureScan terminal commands, and configuration variables.

### Fixed
- **Sanitized API Diagnostics & Logs**: Uniformly standardized all connection test results to return clean, standard success formats (e.g. `Connected successfully. Test search returned: LM7805`) and implemented a robust query parameter filter to scrub sensitive parameters/URLs from all API error exceptions and activity log warnings.
- **Dead Code & Unused Imports Cleanup**: Removed unused imports and legacy variables across all Python files, including `duplicate_checker.py`, `image_handler.py`, `views.py`, and `tools/generate_command_sheet.py`.
- **Unicode Console Output**: Resolved cp1252 encoding and character crashes on Windows terminal environments when testing values containing Ω or µ symbols.

## [1.0.1] — 2026-05-16

### Fixed
- **Multi-Supplier Creation**: All confirmed API hits now create `SupplierPart` records. Previously, only the first supplier was saved when an item was found on multiple distributors (e.g. Mouser AND DigiKey).
- **DigiKey Empty SKU**: Added a three-tier fallback chain for extracting DigiKey Part Numbers (`DigiKeyPartNumber` → `ExactDigiKeyPartNumber` → `ProductVariations` → MPN-based synthetic). Parts from DigiKey are no longer silently dropped when the primary SKU field is empty.
- **DigiKey Price Breaks**: Fixed pricing extraction for DigiKey API v4, which nests `StandardPricing` inside `ProductVariations` instead of at the root level. Added `UnitPrice` single-price fallback.
- **Parameter Sanitization Bypass**: The part update path now routes all parameter data through the same sentinel filters (`is_useless_value`) as the creation path. Empty/placeholder values (`-`, `N/A`, `?`) are no longer written to the database during updates.
- **SupplierPart Backfill**: Legacy `SupplierPart` records created without a `manufacturer_part` FK are automatically backfilled on subsequent imports, making them visible in the standard InvenTree UI.

### Added
- **UI Edit Highlighting**: Manual changes to API-parsed fields are now visually highlighted with an orange left border (`sp-input-edited`), preventing accidental overwrites.
- **SKU Fallback Badge**: Supplier cards using a fallback SKU display a `⚠ SKU Fallback` warning badge so the user can review and correct the value.
- **Dashboard Escape Hatch**: "Back to InvenTree" button added to the SmartParts Dashboard header for kiosk/fullscreen environments.

### Changed
- Diagnostic `print()` statements replaced with production `logger.debug()` calls.
- Test and diagnostic scripts excluded from packaging via `.gitignore`.

## [1.0.0] — 2026-05-10

### Initial Release
- MPN lookup across Mouser, DigiKey, and LCSC with configurable priority merging
- Intelligent fuzzy category matching with persistent learning
- Batch BOM import (Altium CSV/XLSX) with auto-column mapping
- PureScan zero-click warehouse terminal (Transfer, Add, Remove, Stocktake, Info, Undo)
- Auto label printing (Dymo/Zebra via inventreelabelmachine)
- Duplicate detection with update-in-place support
- DataMatrix barcode parsing (ANSI MH10.8.2 / ISO/IEC 15434)
- PUI integration (panels + dashboard widgets)