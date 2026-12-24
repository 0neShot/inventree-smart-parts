# Language Models

With the plugin [inventree-mcp](https://github.com/inventree/inventree-mcp), a language model such as Claude can look up parts, import a BOM or check your data through SmartParts.

You do not need one. SmartParts works with fixed rules, so that the same part always gets the same category and values. A language model uses the same rules through MCP, and is an additional way to work with them.

## Set up

1. Install `inventree-mcp` like any other plugin, turn it on and restart the server. SmartParts adds its tools by itself.
2. Its setting **Read Only** is on by default. The model can then only search and check. Turn it off if it may also create something.
3. Create an API token for each user, and connect your client to `https://<your-server>/plugin/inventree-mcp/mcp/`. The README of inventree-mcp describes how.

## What you can ask

* "Which parts of the board X can we not order yet?"
* "Import the part LM358 from TI and book 10 of them on shelf A3."
* "Check the part 142. Is something missing?"
* "Here is the BOM of our new board. Create the missing parts."
* "Look for values without a unit from the old version, and show me the list."

## What it cannot do

* It has the roles of the user whose token it uses, and nothing more.
* It cannot create a part without looking it up first. If the category is not certain, one has to be chosen.
* It never writes a line of a BOM that is in doubt, but names it.

Each call is in Recent Activity with the user and "MCP".

## All tools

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
| `smartparts_preview_company_merge`, `smartparts_merge_companies` | Merge two companies that are the same, such as "Wuerth" and "Würth" |
| `smartparts_list_direct_suppliers`, `smartparts_add_direct_supplier`, `smartparts_set_direct_supplier` | Manufacturers that sell their parts themselves |
| `smartparts_start_value_check`, `smartparts_get_value_check` | Lists values that SmartParts 1.2.0 and older saved without their unit. Changes nothing |
