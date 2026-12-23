"""
SmartParts tools for language models, offered through the plugin inventree-mcp.

inventree-mcp has the server, the login and the "Read Only" switch. It has no
official way yet for other plugins to add tools (its issue #24), so register() adds
them to its server object. Only register() and _call() know inventree-mcp.

Each tool calls a view of the REST API as the user of the request, so roles and
rules are the same as everywhere else.
"""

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
                    destructive_hint=False,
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
    - category.certain is false: there is no code yet. Choose one of
      category.candidates, or find one with list_categories, ask the user if in
      doubt, and call this again with category_id.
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
    """
    from .part_api import PartImport

    data = {
        "mpn": mpn,
        "manufacturer": manufacturer,
        "category": category_id,
        "code": code,
        "update_existing": update_existing,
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


READING = (
    smartparts_find_part,
    smartparts_check_part,
    smartparts_check_bom,
    smartparts_find_offers,
    smartparts_list_direct_suppliers,
)
WRITING = (
    smartparts_import_part,
    smartparts_receive_stock,
    smartparts_complete_bom,
    smartparts_add_offers,
    smartparts_set_direct_supplier,
)


async def _call(title: str, view, method: str, path: str, data=None, **kwargs) -> dict:
    """
    Call the view as the user of the MCP request.

    The views log what they change. What was only read, and what failed or was
    refused, is logged here, so that every call is in Recent Activity.
    """
    from asgiref.sync import sync_to_async
    from inventree_mcp.proxy import call_view

    values = {"query_params": data} if method == "GET" else {"data": data}
    try:
        answer = await call_view(view, method, URL + path, **values, **kwargs)
    except Exception as e:
        await sync_to_async(_log)("WARNING", f"{title} failed", str(e))
        raise
    if method == "GET":
        values = {**(data or {}), **kwargs}
        details = ", ".join(f"{k}={v}" for k, v in values.items() if v)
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
