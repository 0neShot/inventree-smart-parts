"""
Stock Manager
=============
Creates StockItems and triggers label printing for newly received parts.
All InvenTree model imports are deferred so the module can be imported
at plugin load time without a fully-initialised Django environment.
"""

import logging
from typing import Optional

from .creator import created_by

logger = logging.getLogger("inventree_smart_parts.services.stock")

# InvenTree's own label plugins: one prints on a machine, one creates a PDF file
MACHINE_PLUGIN = "inventreelabelmachine"
PDF_PLUGIN = "inventreelabel"


# ─────────────────────────────────────────────────────────────────────────────
#  StockItem creation
# ─────────────────────────────────────────────────────────────────────────────


def resolve_location(part, location_id=None):
    """
    Return where new stock of the part goes: the given location, otherwise the
    default of the part or its category.

    Raises a ValueError with a message for the user if there is no such place. Only
    an InvenTree without any locations gets stock without one.
    """
    from stock.models import StockLocation

    if location_id:
        location = StockLocation.objects.filter(pk=location_id).first()
        if location is None:
            raise ValueError(f"The stock location {location_id} does not exist.")
    else:
        location = part.get_default_location()
        if location is None:
            if not StockLocation.objects.exists():
                return None
            raise ValueError(
                "Choose a stock location. The part and its category have no default."
            )

    if location.structural:
        raise ValueError(
            f"The stock location '{location.pathstring}' is structural and cannot "
            f"hold stock. Choose another one."
        )
    return location


def create_stock_item(
    part_id: int,
    quantity: float,
    location_id: Optional[int] = None,
    batch: str = "",
    delete_on_deplete: bool = True,
    user=None,
    barcode: str = "",
    supplier_part=None,
) -> dict:
    """
    Create a new StockItem for the given Part.

    Args:
        location_id: See resolve_location
        user: The user who books the stock, shown in the stock history
        barcode: The label on the bag, by which InvenTree finds the item again
        supplier_part: Where the stock is from

    Returns a dict with keys:
        success (bool), stock_id (int|None), message (str)
    """
    from part.models import Part
    from stock.models import StockItem

    try:
        part = Part.objects.get(pk=part_id)
        location = resolve_location(part, location_id)
    except (Part.DoesNotExist, ValueError) as e:
        return {"success": False, "stock_id": None, "message": str(e)}

    try:
        stock_item = StockItem(
            part=part,
            quantity=quantity,
            location=location,
            batch=(batch or "")[:100],
            delete_on_deplete=delete_on_deplete,
            supplier_part=supplier_part,
        )
        if barcode:
            stock_item.assign_barcode(barcode_data=barcode, save=False)
        stock_item.save(user=user, notes=created_by(user))
    except Exception as e:
        logger.error(
            f"Failed to create StockItem for Part {part_id}: {e}", exc_info=True
        )
        return {"success": False, "stock_id": None, "message": str(e)}

    place = f" in {location.pathstring}" if location else ""
    logger.info(
        f"Created StockItem {stock_item.pk} for Part {part_id} "
        f"(qty={quantity}{place}, user={user})"
    )
    return {
        "success": True,
        "stock_id": stock_item.pk,
        "message": f"Stock item created{place} (ID {stock_item.pk})",
    }


# ─────────────────────────────────────────────────────────────────────────────
#  Label template discovery
# ─────────────────────────────────────────────────────────────────────────────


def get_label_templates() -> list:
    """
    Return available StockItem label templates as a list of dicts:
        [{'id': pk, 'name': name}, ...]

    InvenTree moved labels from label.models into report.models.LabelTemplate
    (filtered by model_type='stockitem').  We try the paths in order:
      1. report.models.LabelTemplate  (current InvenTree ≥ 0.15)
      2. label.models.LabelTemplate   (InvenTree 0.13-0.14)
      3. label.models.StockItemLabel  (InvenTree < 0.13 legacy)
    """
    # ── Path 1: report.models.LabelTemplate (current) ────────────
    try:
        from report.models import LabelTemplate

        # Filter to StockItem labels only
        qs = LabelTemplate.objects.filter(
            enabled=True, model_type="stockitem"
        ).order_by("name")
        results = [{"id": t.pk, "name": t.name} for t in qs]
        if results:
            return results
        # If nothing for stockitem, fall back to ALL label templates
        qs_all = LabelTemplate.objects.filter(enabled=True).order_by("name")
        results = [{"id": t.pk, "name": f"{t.name} [{t.model_type}]"} for t in qs_all]
        if results:
            logger.info(
                "get_label_templates: no stockitem-specific templates found, returning all"
            )
            return results
    except ImportError:
        logger.debug("report.models.LabelTemplate not available")
    except Exception as e:
        logger.warning(f"report.models.LabelTemplate query failed: {e}", exc_info=True)

    # ── Path 2: label.models.LabelTemplate (InvenTree 0.13-0.14) ─
    try:
        from label.models import LabelTemplate  # type: ignore[import]

        qs = LabelTemplate.objects.filter(enabled=True).order_by("name")
        results = [{"id": t.pk, "name": t.name} for t in qs]
        if results:
            return results
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"label.models.LabelTemplate query failed: {e}")

    # ── Path 3: StockItemLabel (InvenTree < 0.13 legacy) ─────────
    try:
        from label.models import StockItemLabel  # type: ignore[import]

        qs = StockItemLabel.objects.filter(enabled=True).order_by("name")
        return [{"id": t.pk, "name": t.name} for t in qs]
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"label.models.StockItemLabel query failed: {e}")

    logger.warning(
        "get_label_templates: no label template model found in this InvenTree version"
    )
    return []


def default_label_template(configured: int = 0) -> int:
    """Return the template from the settings, otherwise the first one, or 0."""
    ids = [template["id"] for template in get_label_templates()]
    return configured if configured in ids else next(iter(ids), 0)


# ─────────────────────────────────────────────────────────────────────────────
#  Stock location tree
# ─────────────────────────────────────────────────────────────────────────────


def get_stock_locations() -> list:
    """
    Return the full StockLocation tree as a flat list of dicts for a
    <select> dropdown, showing indented names.

    Uses InvenTree's MPTT tree ordering so the list is already depth-first.
    """
    try:
        from stock.models import StockLocation

        result = []
        # order_by('tree_id', 'lft') gives correct MPTT pre-order traversal
        try:
            qs = StockLocation.objects.all().order_by("tree_id", "lft")
        except Exception:
            qs = StockLocation.objects.all().order_by("name")

        for loc in qs:
            # Calculate depth: count ancestors by checking level attribute (MPTT)
            depth = getattr(loc, "level", 0)
            indent = "\u00a0\u00a0" * depth + ("\u2514\u2500 " if depth else "")
            path = loc.pathstring if hasattr(loc, "pathstring") else loc.name
            description = getattr(loc, "description", "") or ""
            result.append(
                {
                    "id": loc.pk,
                    "name": indent + loc.name,
                    "path": path,
                    "description": description,
                }
            )

        return result

    except Exception as e:
        logger.error(f"get_stock_locations failed: {e}", exc_info=True)
        return []


# ─────────────────────────────────────────────────────────────────────────────
#  Label printing
# ─────────────────────────────────────────────────────────────────────────────


def print_stock_label(
    stock_item_id: int,
    template_id: int,
    plugin_slug: str = "",
    request=None,
) -> dict:
    """
    Trigger InvenTree's built-in label print for a StockItem.

    Routing strategy:
      1. Direct template.print() with the resolved LabelPrintingMixin plugin.
         For machine-based printers (inventreelabelmachine / Dymo), the printer
         is chosen like in InvenTree's print dialog, see _get_printer.
      2. Legacy StockItemLabel fallback (InvenTree < 0.13).

    NOTE: We intentionally bypass the /api/label/print/ REST endpoint.
    That path requires machine-specific serializer fields (e.g. a machine UUID
    ChoiceField built dynamically from the request context) that cannot be
    satisfied by a synthetic RequestFactory request. template.print() is the
    correct internal API.

    The ``plugin_slug`` should be the **key** of a LabelPrintingMixin plugin
    (e.g. ``inventreelabelmachine`` for machine-routed printers like Dymo,
    or ``inventreelabel`` for the built-in PDF generator). Without one, a printer
    is used if there is any, and the PDF generator otherwise.

    Returns: {'success': bool, 'message': str}, and the 'url' of the label if the
    plugin creates a file instead of printing
    """
    # ── Resolve the StockItem ─────────────────────────────────────────────
    try:
        from stock.models import StockItem

        stock_item = StockItem.objects.get(pk=stock_item_id)
    except Exception as e:
        return {
            "success": False,
            "message": f"StockItem {stock_item_id} not found: {e}",
        }

    # ── Resolve the print plugin ──────────────────────────────────────────
    resolved_key = _resolve_print_plugin_key(plugin_slug)

    # ── Strategy 1: Direct template.print() ───────────────────────────────
    try:
        from report.models import LabelTemplate

        template = LabelTemplate.objects.get(pk=template_id)

        from plugin import registry as plugin_registry

        printing_plugins = plugin_registry.with_mixin("labels", active=True)
        output_plugin = None

        if resolved_key:
            output_plugin = next(
                (p for p in printing_plugins if p.slug == resolved_key),
                None,
            )
        if not output_plugin:
            output_plugin = _default_print_plugin(printing_plugins, request)

        if not output_plugin:
            return {
                "success": False,
                "message": (
                    "No active label printing plugin found. "
                    "Enable a printing plugin (e.g. InvenTree Label Machine "
                    "for Dymo/Zebra printers) in InvenTree."
                ),
            }

        printer_name = output_plugin.name
        if output_plugin.slug == MACHINE_PLUGIN:
            printer = _get_printer(request)
            if not printer:
                return {
                    "success": False,
                    "message": "Label not printed: InvenTree has no active label "
                    "printer. Check it in the Admin Center under Machines.",
                }
            printer_name = printer.name
            options = {
                "machine": str(printer.pk),
                "driver_options": _default_options(
                    printer.driver, request, machine=printer
                ),
            }
        else:
            options = _default_options(output_plugin, request)

        output = template.print(
            items=[stock_item],
            plugin=output_plugin,
            options=options,
            user=getattr(request, "user", None),
        )
        logger.info(
            f"Label printed (direct): StockItem {stock_item_id} via template "
            f'"{template.name}" using "{printer_name}"'
        )
        if output and output.output:
            return {
                "success": True,
                "message": "Label created as a file. No label printer is used.",
                "url": output.output.url,
            }
        return {"success": True, "message": f'Label sent to "{printer_name}"'}

    except ImportError:
        logger.debug(
            "report.models.LabelTemplate not available, trying legacy fallback"
        )
    except Exception as e:
        logger.error(f"Label print failed (direct): {e}", exc_info=True)
        return {"success": False, "message": f"Label print error: {e}"}

    # ── Strategy 2: Legacy fallback (InvenTree < 0.13) ────────────────────
    try:
        from label.models import StockItemLabel  # type: ignore[import]
        from label.views import StockItemLabelPrint  # type: ignore[import]

        template = StockItemLabel.objects.get(pk=template_id)

        from django.test import RequestFactory
        from django.contrib.auth.models import AnonymousUser

        factory = RequestFactory()
        fake_req = factory.get("/", {"items": str(stock_item_id)})
        fake_req.user = AnonymousUser()

        view = StockItemLabelPrint()
        view.request = fake_req
        view.print_labels(template, [stock_item])
        logger.info(f"Label printed (legacy API): StockItem {stock_item_id}")
        return {"success": True, "message": "Label sent to printer (legacy API)"}

    except Exception as e:
        logger.error(f"Label print failed (legacy API): {e}", exc_info=True)
        return {"success": False, "message": f"Label print error (legacy): {e}"}


def _get_printer(request):
    """Return the label printer the user used last, otherwise the first one."""
    from common.models import InvenTreeUserSetting
    from machine.registry import registry as machines

    printers = [
        printer
        for driver in machines.get_drivers("label-printer")
        for printer in driver.get_printers(None, None, request=request)
    ]
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        last_used = InvenTreeUserSetting.get_setting(
            "LAST_USED_PRINTING_MACHINES", "", user=user
        ).split(",")
        for pk in last_used:
            for printer in printers:
                if str(printer.pk) == pk:
                    return printer
    return min(printers, key=lambda printer: printer.name, default=None)


def _default_print_plugin(plugins, request):
    """Return a plugin that prints, or the one for PDF files if there is no printer."""
    from plugin import registry as plugin_registry

    by_slug = {plugin.slug: plugin for plugin in plugins}
    if MACHINE_PLUGIN in by_slug and _get_printer(request):
        return by_slug[MACHINE_PLUGIN]

    installed = plugin_registry.with_mixin("labels", active=True, builtin=False)
    return next(iter(installed), None) or by_slug.get(PDF_PLUGIN)


def _default_options(printer, request, **kwargs) -> dict:
    """Return the defaults of the print dialog of a label plugin or printer driver."""
    serializer = printer.get_printing_options_serializer(
        request, data={}, context={"request": request}, **kwargs
    )
    if not serializer:
        return {}
    serializer.is_valid(raise_exception=True)
    return dict(serializer.data)


def _resolve_print_plugin_key(plugin_slug: str) -> str:
    """Resolve user-provided plugin slug to the correct InvenTree plugin key.

    If the user configured a machine-driver plugin (like inventree-dymo-plugin),
    we auto-route to 'inventreelabelmachine' which is the bridge plugin that
    forwards print jobs to machine drivers.
    """
    if not plugin_slug:
        return ""

    slug = plugin_slug.strip().lower()

    # Direct match to known label-printing plugin keys
    from plugin import registry as plugin_registry

    label_plugins = plugin_registry.with_mixin("labels", active=True)
    label_keys = {p.slug for p in label_plugins}

    if slug in label_keys:
        return slug

    # Check if the slug matches a machine-driver plugin (e.g. inventree-dymo-plugin)
    # These need routing through 'inventreelabelmachine'
    all_plugins = plugin_registry.plugins
    for key, p in all_plugins.items():
        p_slug = getattr(p, "slug", "")
        if p_slug == slug or key == slug:
            mro_names = [c.__name__ for c in type(p).__mro__]
            if "MachineDriverMixin" in mro_names:
                logger.info(
                    f'Plugin "{slug}" is a machine driver — routing via inventreelabelmachine'
                )
                return MACHINE_PLUGIN

    # Partial match: try matching by substring
    for key in label_keys:
        if slug in key or key in slug:
            logger.info(f'Plugin slug "{slug}" fuzzy-matched to "{key}"')
            return key

    logger.warning(f'Label plugin "{slug}" not found, using the default')
    return ""
