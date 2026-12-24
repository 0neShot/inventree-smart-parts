"""
SmartParts tools for language models, offered through the plugin inventree-mcp.

inventree-mcp has the server, the login and the "Read Only" switch. It has no
official way yet for other plugins to add tools (its issue #24), so register() adds
them to its server object. Only register() and _call() know inventree-mcp.

Each tool calls a view of the REST API as the user of the request, so roles and
rules are the same as everywhere else.
"""

import json
import logging

logger = logging.getLogger("inventree_smart_parts.mcp")

URL = "/plugin/smartparts/api/v1/"


def register() -> bool:
    """Add the tools to the server of inventree-mcp, if that is installed."""
    try:
        from inventree_mcp.mcp_server import mcp
        from mcp.types import ToolAnnotations
    except ImportError:
        return False
    except Exception as e:
        logger.warning(f"No MCP tools, inventree-mcp could not be loaded: {e}")
        return False

    try:
        # InvenTree loads its plugins again whenever one is changed
        present = {tool.name for tool in mcp._tool_manager.list_tools()}
        for tool in (*READING, *WRITING):
            if tool.__name__ in present:
                mcp.remove_tool(tool.__name__)
            mcp.add_tool(
                tool,
                annotations=ToolAnnotations(
                    read_only_hint=tool in READING,
                    # These change what is there, the others only add something
                    destructive_hint=tool
                    in (
                        smartparts_write_bom,
                        smartparts_correct_category,
                        smartparts_set_direct_supplier,
                    ),
                    idempotent_hint=tool is not smartparts_receive_stock,
                ),
            )
    except Exception as e:
        logger.warning(f"No MCP tools, inventree-mcp has changed: {e}")
        return False
    return True


async def smartparts_find_part(
    mpn: str, manufacturer: str = "", category_id: int | None = None
) -> dict:
    """Search the distributors for a part and show what an import would create.

    Always the first step before smartparts_import_part. Changes nothing.

    - found is false: no exact match. Show the candidates to the user, and call this
      again with the mpn and manufacturer of the chosen one. Do not pick one yourself.
    - existing_part: the part is already in InvenTree. Do not import it again.
      But with other_manufacturer true it is a different part that has the same MPN.
      Ask the user whether to create a separate part, see smartparts_import_part.
    - category.certain is false: there is no code yet. Choose one of
      category.candidates, or find one with list_categories, ask the user if in
      doubt, and call this again with category_id.
      The next import does not remember that choice, smartparts_correct_category does.
    - parameters are saved, dropped_parameters are not, because the category has no
      template for them.
    - errors: distributors that did not answer. The result can be incomplete.

    Args:
        mpn: full manufacturer part number, or order number of a distributor.
        manufacturer: only the part of this manufacturer.
        category_id: InvenTree category to use instead of the one that was found.
    """
    from .part_api import PartLookup

    params = {"mpn": mpn, "manufacturer": manufacturer}
    if category_id is not None:
        params["category"] = category_id
    return await _call("Part search", PartLookup, "GET", "part-lookup/", params)


async def smartparts_import_part(
    mpn: str,
    manufacturer: str,
    category_id: int,
    code: str,
    update_existing: bool = False,
    separate_part: bool = False,
) -> dict:
    """Create a part in InvenTree with manufacturer, suppliers, prices and parameters.

    Take mpn, manufacturer, category.id and code exactly as smartparts_find_part
    returned them. The code is valid for an hour and only for these values. The
    action is "created", "updated" or "skipped" if the part exists already.

    Args:
        mpn: mpn from smartparts_find_part.
        manufacturer: manufacturer from smartparts_find_part.
        category_id: category.id from smartparts_find_part.
        code: code from smartparts_find_part.
        update_existing: add what an existing part lacks. Its values are kept.
        separate_part: create the part although another manufacturer's part has the
            same MPN. Only after the user has explicitly agreed to that.
    """
    from .part_api import PartImport

    data = {
        "mpn": mpn,
        "manufacturer": manufacturer,
        "category": category_id,
        "code": code,
        "update_existing": update_existing,
        "separate_part": separate_part,
    }
    return await _call("Part import", PartImport, "POST", "part-import/", data)


async def smartparts_check_part(part_id: int) -> dict:
    """Check a part in InvenTree for missing or wrong data.

    Finds a missing category, parameters that the category wants but the part lacks,
    empty values, values that do not fit the unit, possible duplicates and why the
    part cannot be ordered. It does not compare the values with the distributors: for
    that, compare with smartparts_find_part.

    Args:
        part_id: ID of the part, for example from list_parts.
    """
    from .part_api import PartCheck

    return await _call(
        "Part check", PartCheck, "GET", f"part-check/{part_id}/", pk=part_id
    )


async def smartparts_start_value_check(after: int = 0) -> dict:
    """Search all parts for values that were saved without their unit.

    SmartParts 1.2.0 and older saved 100 nF as 100, which InvenTree may read as 100 µF.
    This compares such numbers with the distributors in the background and changes no
    part. Follow it with smartparts_get_value_check. A distributor allows only so many
    searches a day, so ask the user first.

    Args:
        after: stopped_after of a check that stopped, to go on from there.
    """
    from .part_api import ValueCheckStart

    return await _call(
        "Value check", ValueCheckStart, "POST", "value-check/", {"after": after}
    )


async def smartparts_get_value_check(job_id: int) -> dict:
    """Show the progress and the result of smartparts_start_value_check.

    - wrong: saved is what InvenTree has, distributor is what it most likely should be.
      Show this to the user. Do not correct anything without their agreement.
    - unchecked: parts or values that could not be compared, and why.
    - stopped_after: not null if the distributors gave no more answers. Start again
      with this number later, for example the next day.

    Args:
        job_id: job from smartparts_start_value_check.
    """
    from .part_api import ValueCheckResult

    return await _call(
        "Value check result",
        ValueCheckResult,
        "GET",
        f"value-check/{job_id}/",
        pk=job_id,
    )


async def smartparts_receive_stock(
    part_id: int, quantity: float, location_id: int | None = None, batch: str = ""
) -> dict:
    """Book new stock of a part. Each call adds another stock item.

    Args:
        part_id: ID of the part.
        quantity: how many arrived.
        location_id: stock location, for example from list_locations. Without it the
            default location of the part or its category is used. If there is none,
            ask the user.
        batch: batch or lot code from the label.
    """
    from .part_api import ReceiveStock

    data = {"quantity": quantity, "location": location_id, "batch": batch}
    return await _call(
        "Stock receipt",
        ReceiveStock,
        "POST",
        f"receive-stock/{part_id}/",
        data,
        pk=part_id,
    )


async def smartparts_check_bom(assembly_id: int) -> dict:
    """List the parts of an assembly that cannot be ordered yet, and why.

    What to do for each reason:
    - direct_supplier: smartparts_complete_bom adds the supplier parts.
    - no_supplier_part: smartparts_find_offers, then smartparts_add_offers.
    - no_mpn: the part needs a manufacturer part with an MPN. Ask the user.
    - others: the part, its supplier or its own BOM has to be changed in InvenTree.

    Args:
        assembly_id: ID of the assembly part.
    """
    from .api import BomCheck

    return await _call(
        "BOM check", BomCheck, "GET", f"bom-check/{assembly_id}/", pk=assembly_id
    )


async def smartparts_complete_bom(assembly_id: int) -> dict:
    """Add the missing supplier parts of direct suppliers for an assembly.

    Only for parts with the reason direct_supplier in smartparts_check_bom.

    Args:
        assembly_id: ID of the assembly part.
    """
    from .api import BomCheck

    return await _call(
        "BOM completion",
        BomCheck,
        "POST",
        f"bom-check/{assembly_id}/",
        {},
        pk=assembly_id,
    )


async def smartparts_find_offers(part_id: int) -> dict:
    """Search the distributors for order numbers and prices of an existing part.

    An offer with same_manufacturer false may be another part with the same MPN.

    Args:
        part_id: ID of the part. It needs a manufacturer part with an MPN.
    """
    from .api import FindSuppliers

    return await _call(
        "Offer search", FindSuppliers, "GET", f"find-suppliers/{part_id}/", pk=part_id
    )


async def smartparts_add_offers(part_id: int, skus: list[str]) -> dict:
    """Create supplier parts from offers of smartparts_find_offers.

    Args:
        part_id: ID of the part.
        skus: sku of each offer to add. Others are refused.
    """
    from .api import FindSuppliers

    data = {"add": True, "skus": skus}
    return await _call(
        "Adding offers",
        FindSuppliers,
        "POST",
        f"find-suppliers/{part_id}/",
        data,
        pk=part_id,
    )


async def smartparts_list_direct_suppliers() -> dict:
    """List the manufacturers and which of them sell their parts themselves.

    For such a direct supplier, for example a sponsor, SmartParts creates the
    supplier parts itself, with the MPN as order number.
    """
    from .api import DirectSupplierList

    return await _call(
        "List of direct suppliers", DirectSupplierList, "GET", "direct-suppliers/"
    )


async def smartparts_add_direct_supplier(name: str) -> dict:
    """Create a company that sells its parts itself, for example a new sponsor.

    Only if the user asks for it and the company is not in InvenTree. If it is there,
    also in another spelling, use smartparts_set_direct_supplier.

    Args:
        name: Name of the company, as the distributors write the manufacturer.
    """
    from .api import DirectSupplierList

    return await _call(
        "New direct supplier",
        DirectSupplierList,
        "POST",
        "direct-suppliers/",
        {"name": name},
    )


async def smartparts_set_direct_supplier(company_id: int, enabled: bool) -> dict:
    """Turn on or off that a manufacturer sells its parts itself.

    Only if the user asks for it, because it affects all parts of the manufacturer:
    on creates the missing supplier parts, off deactivates those created this way.
    Call it again while "missing" is not 0.

    Args:
        company_id: ID of the manufacturer from smartparts_list_direct_suppliers.
        enabled: true to turn it on.
    """
    from .api import DirectSupplierDetail

    return await _call(
        "Direct supplier change",
        DirectSupplierDetail,
        "POST",
        f"direct-suppliers/{company_id}/",
        {"enabled": enabled},
        pk=company_id,
    )


async def smartparts_preview_company_merge(
    company_id: int, old_company_id: int
) -> dict:
    """Show what moves if a company is merged into another one. Changes nothing.

    For companies that are the same, for example "Wuerth" and "Würth". Show the user
    the counts and which company stays, then use smartparts_merge_companies.

    Args:
        company_id: ID of the company that stays.
        old_company_id: ID of the company that is merged into it.
    """
    from .api import CompanyMerge

    return await _call(
        "Preview of a company merge",
        CompanyMerge,
        "GET",
        f"direct-suppliers/{company_id}/merge/",
        {"source": old_company_id},
        pk=company_id,
    )


async def smartparts_merge_companies(company_id: int, old_company_id: int) -> dict:
    """Move all parts, orders and stock of a company to another one.

    It cannot be undone. Only after the user has seen the answer of
    smartparts_preview_company_merge and agreed to it. The old company is set
    inactive. While "enabled" is true and "missing" is not 0, continue with
    smartparts_set_direct_supplier.

    Args:
        company_id: ID of the company that stays.
        old_company_id: ID of the company that is merged into it.
    """
    from .api import CompanyMerge

    return await _call(
        "Company merge",
        CompanyMerge,
        "POST",
        f"direct-suppliers/{company_id}/merge/",
        {"source": old_company_id},
        pk=company_id,
    )


async def smartparts_read_bom(
    assembly_id: int,
    text: str = "",
    bom_id: int | None = None,
    columns: dict[str, str] | None = None,
    edits: dict[str, dict[str, str]] | None = None,
) -> dict:
    """Read a BOM file, for example from Altium, and show each line. Changes nothing.

    Always the first step of a BOM import. Then show the user what was read:
    - columns: the header that was used for mpn, manufacturer, references
      (designators), amount and description. Choose others with columns.
    - rows with clear false are never written. Either the MPN is in doubt, several
      parts have it, there is none, or the part is from other_manufacturer. Ask the
      user and correct the line with edits. Do not guess.
    - other_manufacturer: the part with this MPN is from another manufacturer than in
      the file, so it is a different one. If the user explicitly agrees to a separate
      part, add "separate_part": "yes" to the edits of the line.
    - status "missing": smartparts_create_bom_parts creates these parts.
    - in_bom: "" is new, "same" is there already, "changed" is different in the BOM.
    - not_in_file: parts of the BOM that the file does not have. Nothing removes them.

    Args:
        assembly_id: ID of the assembly part. It must exist.
        text: the content of the CSV file, unchanged. For an Excel file, its table
            as CSV.
        bom_id: instead of text, to read the same file again with corrections.
        columns: for example {"mpn": "Value"}, with "" for none.
        edits: by the numbers in "rows" of a line, for example
            {"3": {"mpn": "LM358", "manufacturer": "TI"}}. Send all corrections
            again each time.
    """
    from .bom_api import BomRead

    params = {
        "text": text,
        "bom": bom_id,
        "columns": json.dumps(columns or {}),
        "edits": json.dumps(edits or {}),
    }
    params = {key: value for key, value in params.items() if value}
    return await _call(
        "BOM reading", BomRead, "GET", f"bom/{assembly_id}/", params, pk=assembly_id
    )


async def smartparts_create_bom_parts(bom_id: int) -> dict:
    """Create the missing parts of a BOM from the distributors, in the background.

    Only for clear lines with the status "missing". Follow the job with
    smartparts_get_job, then call smartparts_write_bom.

    Args:
        bom_id: bom_id from smartparts_read_bom, after the user has agreed.
    """
    from .bom_api import BomWrite

    data = {"action": "create"}
    return await _call(
        "Creating BOM parts", BomWrite, "POST", f"bom/{bom_id}/", data, pk=bom_id
    )


async def smartparts_get_job(job_id: int) -> dict:
    """Show the progress of smartparts_create_bom_parts.

    It takes some seconds for each part. "waiting" means that InvenTree's background
    worker does not run. "errors" names the parts that were not created, and why.

    Args:
        job_id: job from smartparts_create_bom_parts.
    """
    from .bom_api import ImportJob

    return await _call("Job status", ImportJob, "GET", f"job/{job_id}/", pk=job_id)


async def smartparts_write_bom(bom_id: int, update: bool = False) -> dict:
    """Add the new lines of a BOM file to the assembly.

    Only clear lines whose part exists are written. All others are in "left", tell
    the user about them. What the BOM has already is not added again.

    Args:
        bom_id: bom_id from smartparts_read_bom, after the user has agreed.
        update: instead of adding lines, change the amount and designators of those
            with in_bom "changed" to what the file says.
    """
    from .bom_api import BomWrite

    data = {"action": "update" if update else "add"}
    return await _call(
        "Writing BOM", BomWrite, "POST", f"bom/{bom_id}/", data, pk=bom_id
    )


async def smartparts_check_categories(show_all: bool = False) -> dict:
    """List categories of the distributors that are mapped wrong or not for certain.

    For each distributor_category:
    - mapped_to: where the next part goes, null if that is not certain. candidates are
      the ones that fit equally well.
    - parts_elsewhere: parts in the default category or in another one than mapped_to.
      examples names them with the category they are in, at most 20.
    - learned: a user has corrected it before.
    parameters has the parameters of each category. They help to see what fits: parts
    get only the parameters of their category.

    Either the mapping is wrong or the part. Suggest a category for each to the user,
    then use smartparts_correct_category. list_categories shows all categories.

    Args:
        show_all: also list those that look right.
    """
    from .category_api import CategoryMapping

    params = {"all": "true"} if show_all else {}
    return await _call(
        "Category check", CategoryMapping, "GET", "category-mapping/", params
    )


async def smartparts_correct_category(
    distributor_category: str, category_id: int, part_ids: list[int] | None = None
) -> dict:
    """Set where parts of a distributor category go from now on, and move parts there.

    Affects every later import, so only after the user has agreed. Moved parts get the
    parameters of the new category and lose those that only the old one asked for,
    except values a user has changed. not_moved: parts that stayed, with the reason.

    Args:
        distributor_category: exactly as in smartparts_check_categories or
            smartparts_find_part.
        category_id: ID of the category in InvenTree.
        part_ids: parts to move there, at most 20. Other parts stay where they are.
    """
    from .category_api import CategoryMapping

    data = {
        "distributor_category": distributor_category,
        "category": category_id,
        "parts": part_ids or [],
    }
    return await _call(
        "Category correction", CategoryMapping, "POST", "category-mapping/", data
    )


async def smartparts_get_mapping_list(list_name: str) -> dict:
    """Show one of the lists that SmartParts uses to translate distributor data.

    Only for administrators. Changes nothing. The lists:
    - categories: category of a distributor, and the one in InvenTree it belongs to.
      missing: that category does not exist any more, so the entry needs a new one.
    - synonyms: words that distributors use for a category, and the user's word.
    - parameters: what distributors call a parameter, and its name in InvenTree.
      ignored: it is never imported.
    - unknown_parameters: sent by distributors, but in no list yet, with how often.
    category_choices and parameter_choices are what an entry can be set to.

    Args:
        list_name: categories, synonyms, parameters or unknown_parameters.
    """
    from .lists_api import MappingLists

    return await _call(
        "Mapping list", MappingLists, "GET", "mapping-lists/", {"list": list_name}
    )


async def smartparts_change_mapping_list(
    list_name: str,
    name: str,
    value: str = "",
    ignored: bool = False,
    remove: bool = False,
) -> dict:
    """Add, change or remove one entry of smartparts_get_mapping_list.

    Only for administrators. Affects every later import, so only after the user has
    agreed. Existing parts stay as they are; smartparts_correct_category also moves
    parts. Returns the entry as it is now, null after it was removed.

    Args:
        list_name: categories, synonyms or parameters. To sort out an unknown
            parameter, add it to parameters.
        name: what the distributor calls it. An entry with this name is replaced.
        value: what it is in InvenTree. A category needs its full path, exactly as in
            category_choices.
        ignored: never import this parameter. Only for parameters, without a value.
        remove: remove the entry.
    """
    from .lists_api import MappingLists

    data = {
        "list": list_name,
        "name": name,
        "value": value,
        "ignored": ignored,
        "remove": remove,
    }
    answer = await _call(
        "Mapping list change", MappingLists, "POST", "mapping-lists/", data
    )
    entries = [entry for entry in answer[list_name] if entry["name"] == name.strip()]
    return {"entry": entries[0] if entries else None}


READING = (
    smartparts_get_mapping_list,
    smartparts_check_categories,
    smartparts_read_bom,
    smartparts_get_job,
    smartparts_find_part,
    smartparts_check_part,
    smartparts_check_bom,
    smartparts_find_offers,
    smartparts_list_direct_suppliers,
    smartparts_preview_company_merge,
    smartparts_get_value_check,
)
WRITING = (
    smartparts_change_mapping_list,
    smartparts_correct_category,
    smartparts_create_bom_parts,
    smartparts_write_bom,
    smartparts_import_part,
    smartparts_receive_stock,
    smartparts_complete_bom,
    smartparts_add_offers,
    smartparts_add_direct_supplier,
    smartparts_set_direct_supplier,
    smartparts_merge_companies,
    smartparts_start_value_check,
)


async def _call(title: str, view, method: str, path: str, data=None, **kwargs) -> dict:
    """
    Call the view as the user of the MCP request.

    The views log what they change. What was only read, and what failed or was
    refused, is logged here, so that every call is in Recent Activity. Only the
    progress of a job is not, because it is asked for again and again.
    """
    from asgiref.sync import sync_to_async
    from inventree_mcp.proxy import call_view

    values = {"query_params": data} if method == "GET" else {"data": data}
    try:
        answer = await call_view(view, method, URL + path, **values, **kwargs)
    except Exception as e:
        await sync_to_async(_log)("WARNING", f"{title} failed", str(e))
        raise
    if method == "GET" and title not in ("Job status", "Value check result"):
        values = {**(data or {}), **kwargs}
        details = ", ".join(f"{k}={v}" for k, v in values.items() if v)
        details = details[:200]  # the text of a BOM can be long
        await sync_to_async(_log)("INFO", title, details)
    return answer


def _log(level: str, message: str, details: str) -> None:
    from inventree_mcp.context import get_current_user

    from .services.activity_logger import log_activity

    try:
        user = get_current_user()
    except PermissionError:
        user = None
    log_activity(level, message, details, user, "MCP")
