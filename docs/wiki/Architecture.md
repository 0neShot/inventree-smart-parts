# Architecture

SmartParts is a plugin for InvenTree in Python. How to start a local InvenTree and run the tests is in [CONTRIBUTING.md](https://github.com/0neShot/inventree-smart-parts/blob/main/CONTRIBUTING.md).

```mermaid
flowchart TD
    A[Import dialog] --> S
    B[Scan menu] --> S
    C[BOM and new parts in the worker] --> S
    D[REST API and MCP] --> S
    S[part_search: ask all distributors, merge, find the category] --> P[part_creator: check for duplicates, write]
    P --> I[(InvenTree)]
```

Every way in uses the same services, so that all of them find and create the same.

## Where to find what

| Path in `inventree_smart_parts/` | Content |
| :--- | :--- |
| `core.py` | The plugin: settings, tabs, addresses, events |
| `supplier_import.py` | Distributors in InvenTree's import dialog |
| `api.py`, `part_api.py`, `bom_api.py` | The REST API, with InvenTree's roles |
| `mcp_tools.py` | The tools for language models. They call the REST API |
| `views.py` | Older addresses, and routes that are no DRF views |
| `api_clients/` | One client for each distributor |
| `services/part_search.py` | Search, merge and category |
| `services/part_creator.py` | Creates and updates parts |
| `services/category_mapper.py`, `category_kinds.py` | Finds the category by the kind of part |
| `services/parameter_normalizer.py` | Names, values and units of parameters |
| `services/label_formats/` | One module for each label format |
| `services/bom_file.py`, `bom_import.py` | Reads a BOM and prepares InvenTree's importer |
| `services/order_check.py`, `direct_suppliers.py` | Supplier parts |
| `services/value_check.py` | Finds values without a unit |
| `services/mapping_store.py` | Lists that SmartParts learns |
| `services/mapping_lists.py` | The same lists for the Admin Center, one entry at a time |
| `services/status.py` | What is missing for SmartParts to work completely |
| `services/activity_logger.py` | Recent Activity |
| `batch/jobs.py` | Long work in the background worker |
| `static/` | Tabs, the page of SmartParts (`status_page.js`, `admin_page.js`) and the scanner |

## Rules

* InvenTree's own functions come first. SmartParts only adds what is missing.
* Nothing is guessed silently. What is not certain is shown to the user.
* Everything that writes checks the roles and is logged with the user and the way.
* Lists that grow are not settings, because a setting holds 2000 characters. They go through `mapping_store.py`.
* Work that can take longer than a request runs in the worker, in short steps. Its state is a `DataOutput` of InvenTree.
* Tests never call a distributor.
