"""
Smart Parts Plugin – Core
=========================
Plugin class definition with all InvenTree mixins, settings, and URL routing.
"""

import logging
import posixpath

from django.core.validators import MinValueValidator
from django.urls import path

from plugin import InvenTreePlugin
from plugin.mixins import (
    EventMixin,
    SettingsMixin,
    SupplierBarcodeMixin,
    UrlsMixin,
    UserInterfaceMixin,
)

from .supplier_import import SupplierImportMixin

logger = logging.getLogger("inventree_smart_parts")


def _print_plugin_choices():
    """Return the active label plugins for the settings page."""
    from plugin import registry

    plugins = registry.with_mixin("labels", active=True)
    return [("", "Automatic")] + [(p.slug, str(p.human_name)) for p in plugins]


class SmartPartsPlugin(
    UserInterfaceMixin,
    SupplierBarcodeMixin,
    EventMixin,
    SupplierImportMixin,
    SettingsMixin,
    UrlsMixin,
    InvenTreePlugin,
):
    """
    InvenTree Smart Parts – Intelligent Inventory Assistant.

    Automates part creation by looking up MPNs across multiple distributor APIs,
    merging data with configurable priority, mapping categories via fuzzy matching,
    and supporting resilient batch imports.
    """

    # ── Plugin Metadata ──────────────────────────────────────────────
    NAME = "SmartParts"
    SLUG = "smartparts"
    TITLE = "Smart Parts – Inventory Assistant"
    DESCRIPTION = (
        "Automates part creation from MPN lookup. "
        "Fetches data from Mouser, DigiKey, LCSC, element14/Farnell, and TME. "
        "Maps categories, detects duplicates, and supports batch Excel import."
    )
    VERSION = "1.2.0"
    MIN_VERSION = "1.6.0"
    AUTHOR = "StarkStrom Engineering"

    # ── Plugin Settings (Admin-configurable) ─────────────────────────
    SETTINGS = {
        # ── Mouser ──
        "MOUSER_API_KEY": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "Mouser API Key",
            "description": "API key for Mouser Electronics Search API v2",
            "default": "",
        },
        "MOUSER_ENABLED": {
            "name": "Enable Mouser",
            "description": "Enable or disable Mouser as a data source",
            "default": True,
            "validator": bool,
        },
        "MOUSER_DAILY_LIMIT": {
            "name": "Mouser Requests per Day",
            "description": (
                "How many requests your key allows per day. SmartParts shows what is "
                "left and warns before the end. 0 = no limit."
            ),
            "default": 1000,
            "validator": [int, MinValueValidator(0)],
        },
        # ── DigiKey ──
        "DIGIKEY_CLIENT_ID": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "DigiKey Client ID",
            "description": "OAuth2 Client ID for DigiKey API v4",
            "default": "",
        },
        "DIGIKEY_CLIENT_SECRET": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "DigiKey Client Secret",
            "description": "OAuth2 Client Secret for DigiKey API v4",
            "default": "",
        },
        "DIGIKEY_ENABLED": {
            "name": "Enable DigiKey",
            "description": "Enable or disable DigiKey as a data source",
            "default": True,
            "validator": bool,
        },
        "DIGIKEY_DAILY_LIMIT": {
            "name": "DigiKey Requests per Day",
            "description": (
                "How many requests your key allows per day. SmartParts shows what is "
                "left and warns before the end. 0 = the limit that DigiKey sends itself."
            ),
            "default": 0,
            "validator": [int, MinValueValidator(0)],
        },
        # ── LCSC ──
        "LCSC_ENABLED": {
            "name": "Enable LCSC",
            "description": "Enable or disable LCSC as a data source (no API key required)",
            "default": True,
            "validator": bool,
        },
        "LCSC_DAILY_LIMIT": {
            "name": "LCSC Requests per Day",
            "description": (
                "How many requests your key allows per day. SmartParts shows what is "
                "left and warns before the end. 0 = no limit."
            ),
            "default": 0,
            "validator": [int, MinValueValidator(0)],
        },
        # ── element14 / Farnell / Newark ──
        "ELEMENT14_API_KEY": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "element14 API Key",
            "description": (
                "API key for the element14 Product Search REST API. "
                "Covers Farnell (EU), Newark (US), and element14 (Asia-Pacific). "
                "Register at https://partner.element14.com/"
            ),
            "default": "",
        },
        "ELEMENT14_STORE": {
            "name": "element14 Store / Storefront",
            "description": (
                "Regional storefront to query. Examples: "
                "uk.farnell.com  de.farnell.com  fr.farnell.com  "
                "www.newark.com  au.element14.com  sg.element14.com  in.element14.com"
            ),
            "default": "uk.farnell.com",
        },
        "ELEMENT14_ENABLED": {
            "name": "Enable element14 / Farnell",
            "description": "Enable or disable element14/Farnell as a data source",
            "default": False,
            "validator": bool,
        },
        "ELEMENT14_DAILY_LIMIT": {
            "name": "element14 Requests per Day",
            "description": (
                "How many requests your key allows per day. SmartParts shows what is "
                "left and warns before the end. 0 = no limit."
            ),
            "default": 1000,
            "validator": [int, MinValueValidator(0)],
        },
        # ── TME ──
        "TME_API_TOKEN": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "TME API Token",
            "description": (
                "Public API token for the TME REST API (HMAC-SHA1 signed). "
                "Obtain from https://developers.tme.eu/"
            ),
            "default": "",
        },
        "TME_API_SECRET": {
            "protected": True,  # InvenTree's API only shows ***
            "name": "TME API Secret",
            "description": ("Secret API key used to sign TME requests"),
            "default": "",
        },
        "TME_COUNTRY": {
            "name": "TME Country Code",
            "description": (
                "ISO 3166-1 alpha-2 country code for TME pricing and stock. "
                "Examples: DE  PL  GB  US  FR  NL"
            ),
            "default": "DE",
        },
        "TME_CURRENCY": {
            "name": "TME Currency",
            "description": "Currency for TME price breaks (e.g. EUR, USD, GBP, PLN)",
            "default": "EUR",
        },
        "TME_ENABLED": {
            "name": "Enable TME",
            "description": "Enable or disable TME as a data source",
            "default": False,
            "validator": bool,
        },
        "TME_DAILY_LIMIT": {
            "name": "TME Requests per Day",
            "description": (
                "How many requests your key allows per day. SmartParts shows what is "
                "left and warns before the end. 0 = no limit."
            ),
            "default": 0,
            "validator": [int, MinValueValidator(0)],
        },
        # ── Data Merging ──
        "API_PRIORITY": {
            "name": "API Priority Order",
            "description": (
                "Comma-separated priority order for data merging. "
                "First source wins for each field. "
                "Valid tokens: mouser, digikey, lcsc, element14, tme. "
                "Example: mouser,digikey,element14,tme,lcsc"
            ),
            "default": "mouser,digikey,element14,tme,lcsc",
        },
        # ── Category Mapping ──
        "FUZZY_THRESHOLD": {
            "name": "Fuzzy Match Threshold",
            "description": (
                "Minimum confidence score (0-100) for category auto-mapping. "
                "Lower = more permissive. Recommended: 45."
            ),
            "default": 45,
            "validator": int,
        },
        "DEFAULT_CATEGORY": {
            "name": "Default Category",
            "description": (
                "InvenTree category for parts whose category is not found or not certain. "
                "Leave empty to require manual selection."
            ),
            "default": "Uncategorized",
        },
        # ── Duplicate Handling ──
        "DUPLICATE_ACTION": {
            "name": "Duplicate Part Action",
            "description": "What to do when a part with the same MPN already exists (ask, update, skip)",
            "default": "ask",
        },
        # ── General ──
        "AUTO_CREATE_MANUFACTURERS": {
            "name": "Auto-create Manufacturers",
            "description": "Automatically create manufacturer companies if they do not exist",
            "default": True,
            "validator": bool,
        },
        "AUTO_CREATE_SUPPLIERS": {
            "name": "Auto-create Suppliers",
            "description": "Automatically create supplier companies if they do not exist",
            "default": True,
            "validator": bool,
        },
        "COMPLETE_NEW_PARTS": {
            "name": "Complete New Parts",
            "description": (
                "Complete parts that are created without SmartParts, for example with "
                "InvenTree's 'Import from File', in the background. Only if the name "
                "or IPN is exactly an MPN that one manufacturer has. Existing values "
                "are kept. Needs 'Enable event integration'."
            ),
            "default": False,
            "validator": bool,
        },
        "LOG_RETENTION_DAYS": {
            "name": "Log Retention (days)",
            "description": "Number of days to keep plugin activity logs (0 = forever)",
            "default": 365,
            "validator": int,
        },
        # ── Parameter Filtering ──
        "LIMIT_PARAMETERS_TO_CATEGORY": {
            "name": "Limit Parameters to Category Templates",
            "description": (
                "When enabled, only import parameters that have a matching "
                "ParameterTemplate defined in the part's InvenTree category (or "
                "any ancestor category). Dropped parameters are audited in "
                "dry-run and full_response API calls. "
                "Disable to import all normalized supplier parameters."
            ),
            "default": True,
            "validator": bool,
        },
        # ── Stock & Label ──
        "DEFAULT_STOCK_LABEL": {
            "name": "Default Stock Label Template",
            "description": (
                "Label template that is selected when stock is received. "
                "If empty, the first stock item template is selected."
            ),
            "default": "",
            "model": "report.labeltemplate",
            "model_filters": {"model_type": "stockitem", "enabled": True},
        },
        "DEFAULT_PRINT_PLUGIN": {
            "name": "Default Label Printer Plugin",
            "description": (
                "Where stock labels are printed. Automatic uses your last used "
                "label printer. Without a printer, the label is created as a PDF."
            ),
            "default": "",
            "choices": _print_plugin_choices,
        },
    }

    # ── PUI Integration (Modern React UI) ──────────────────────────────
    STATIC_URL_BASE = "/static/plugins/smartparts/inventree_smart_parts/ui"

    ADMIN_PAGE = "smartparts-admin"
    PAGE = "smartparts-status"

    def page_url(self, user) -> str:
        """Return the address of the page of SmartParts that the user can open."""
        from django.conf import settings

        base = f"/{settings.FRONTEND_URL_BASE}"
        if user.is_staff:
            return f"{base}/settings/admin/{self.ADMIN_PAGE}/"
        return f"{base}/core/index/{self.PAGE}/"

    def get_ui_panels(self, request, context, **kwargs):
        """Add the page of SmartParts, and panels for assemblies and manufacturers."""
        from django.conf import settings
        from users.permissions import check_user_role

        from .services import status

        panels = []

        # A page of its own under "Plugin Provided". Administrators have it in the
        # Admin Center with the lists, everyone else in the System Overview.
        page = context.get("target_model")
        if page == "admincenter" and request.user.is_staff:
            panels.append(
                {
                    "key": self.ADMIN_PAGE,
                    "title": "SmartParts",
                    "icon": "ti:cpu:outline",
                    "source": f"{self.STATIC_URL_BASE}/admin_page.js:renderAdminPage",
                    "context": {
                        "checks": status.checks(self),
                        "settings_url": f"/{settings.FRONTEND_URL_BASE}/settings/admin/plugin/smartparts/",
                    },
                }
            )
        elif page == "core" and not request.user.is_staff:
            panels.append(
                {
                    "key": self.PAGE,
                    "title": "SmartParts",
                    "icon": "ti:cpu:outline",
                    "source": f"{self.STATIC_URL_BASE}/status_page.js:renderStatusPage",
                    "context": {"checks": status.checks(self)},
                }
            )

        if page == "purchasing" and check_user_role(
            request.user, "purchase_order", "view"
        ):
            panels.append(
                {
                    "key": "smartparts-direct-suppliers",
                    "title": "Direct Suppliers",
                    "icon": "ti:truck-delivery:outline",
                    "source": f"{self.STATIC_URL_BASE}/direct_suppliers_page.js:renderDirectSuppliersPage",
                    "context": {
                        "can_change": all(
                            check_user_role(request.user, "purchase_order", role)
                            for role in ("add", "change")
                        ),
                        "can_merge": all(
                            check_user_role(request.user, "purchase_order", role)
                            for role in ("add", "change", "delete")
                        ),
                    },
                }
            )

        if context.get("target_model") == "part" and self._is_assembly(
            context.get("target_id")
        ):
            if check_user_role(request.user, "bom", "add"):
                panels.append(
                    {
                        "key": "smartparts-bom-import",
                        "title": "Import BOM",
                        "icon": "ti:file-import:outline",
                        "source": f"{self.STATIC_URL_BASE}/bom_import_panel.js:renderBomImportPanel",
                    }
                )
            panels.append(
                {
                    "key": "smartparts-order-check",
                    "title": "Order Check",
                    "icon": "ti:shopping-cart:outline",
                    "source": f"{self.STATIC_URL_BASE}/order_check_panel.js:renderOrderCheckPanel",
                }
            )

        if context.get("target_model") == "company" and self._is_manufacturer(
            context.get("target_id")
        ):
            panels.append(
                {
                    "key": "smartparts-direct-supplier",
                    "title": "Direct Supplier",
                    "icon": "ti:truck-delivery:outline",
                    "source": f"{self.STATIC_URL_BASE}/direct_supplier_panel.js:renderDirectSupplierPanel",
                }
            )

        return panels

    @staticmethod
    def _is_assembly(part_id) -> bool:
        from part.models import Part

        try:
            return Part.objects.filter(pk=part_id, assembly=True).exists()
        except ValueError:
            return False

    @staticmethod
    def _is_manufacturer(company_id) -> bool:
        from company.models import Company

        try:
            return Company.objects.filter(pk=company_id, is_manufacturer=True).exists()
        except ValueError:
            return False

    def get_ui_dashboard_items(self, request, context, **kwargs):
        """Add a widget that says what is missing and links to the page."""
        from .services import status

        return [
            {
                "key": "smartparts-dashboard-widget",
                "title": "Smart Parts",
                "description": "Says whether SmartParts works, and links to its page",
                "icon": "ti:cpu:outline",
                "source": f"{self.STATIC_URL_BASE}/smartparts_dashboard.js:renderSmartPartsDashboard",
                "context": {"checks": status.checks(self)},
                "options": {
                    "width": 4,
                    "height": 2,
                },
            },
        ]

    def get_ui_navigation_items(self, request, context, **kwargs):
        """Return custom navigation items (empty: accessed via sidebar under 'Plugin provided')."""
        return []

    # ── EventMixin Handler ───────────────────────────────────────────
    def wants_process_event(self, event):
        """New manufacturer parts, new parts, and parts that may have been moved."""
        if event == "part_part.created":
            return bool(self.get_setting("COMPLETE_NEW_PARTS"))
        return event in ("company_manufacturerpart.created", "part_part.saved")

    def process_event(self, event, *args, **kwargs):
        """
        Make a new part of a direct supplier orderable. If a part was moved, learn
        its category and add the parameters of it. Complete new parts if that is
        turned on. Runs in the worker.
        """
        from .services import (
            category_learning,
            category_parameters,
            direct_suppliers,
            new_parts,
            part_search,
        )

        if event == "part_part.saved":
            category_learning.learn_from_move(
                kwargs.get("id"), part_search.default_category_id(self)
            )
            category_parameters.fill_after_move(self, kwargs.get("id"))
        elif event == "part_part.created":
            new_parts.complete_new(self, kwargs.get("id"))
        else:
            direct_suppliers.complete_new(kwargs.get("id"))

    # ── Background jobs ──────────────────────────────────────────────────────────────────────────────────────────────
    def run_batch_step(self, job_id):
        """Continue to create parts. Runs in the worker."""
        from .batch import jobs

        jobs.run_step(self, job_id)

    def run_value_check_step(self, job_id):
        """Continue a check of saved values. Runs in the worker."""
        from .services import value_check

        value_check.run_step(self, job_id)

    # ── BarcodeMixin Handler ─────────────────────────────────────────
    def scan(self, barcode_data, user=None, **kwargs):
        """
        Scan a barcode against SmartParts part database.
        Called by InvenTree's native /api/barcode/ endpoint.
        """
        from rest_framework.exceptions import PermissionDenied

        try:
            from .services.barcode_decoder import parse_barcode
            from .services.scan import booked_item, clean
            from part.models import Part
            from company.models import ManufacturerPart, SupplierPart

            # InvenTree itself finds only the first label of a stock item
            item = booked_item(clean(barcode_data))
            if item:
                return {"stockitem": item.format_matched_response(user=user)}

            parsed = parse_barcode(str(barcode_data))
            mpn = (parsed.mpn or "").strip()
            sku = (parsed.supplier_sku or "").strip()

            part = None
            if mpn:
                mfg = (
                    ManufacturerPart.objects.filter(MPN__iexact=mpn)
                    .select_related("part")
                    .first()
                )
                if mfg and mfg.part:
                    part = mfg.part
                if not part:
                    part = (
                        Part.objects.filter(IPN__iexact=mpn).first()
                        or Part.objects.filter(name__iexact=mpn).first()
                    )
                if not part:
                    sup = (
                        SupplierPart.objects.filter(SKU__iexact=mpn)
                        .select_related("part")
                        .first()
                    )
                    if sup and sup.part:
                        part = sup.part
            if not part and sku:
                sup = (
                    SupplierPart.objects.filter(SKU__iexact=sku)
                    .select_related("part")
                    .first()
                )
                if sup and sup.part:
                    part = sup.part

            if part and hasattr(part, "format_matched_response"):
                return {"part": part.format_matched_response(user=user)}
            elif part:
                return {
                    "part": {
                        "pk": part.pk,
                        "name": part.name,
                        "url": (
                            part.get_absolute_url()
                            if hasattr(part, "get_absolute_url")
                            else f"/web/part/{part.pk}"
                        ),
                    }
                }
        except PermissionDenied:
            raise  # InvenTree answers with 403
        except Exception as exc:
            logger.warning(f"SmartParts: scan error: {exc}")
        return None

    def extract_barcode_fields(self, barcode_data):
        """Return what the label contains, with InvenTree's names for the fields."""
        from .services.barcode_decoder import parse_barcode

        label = parse_barcode(str(barcode_data))
        fields = {
            self.MANUFACTURER_PART_NUMBER: label.mpn,
            self.SUPPLIER_PART_NUMBER: label.supplier_sku,
            self.CUSTOMER_ORDER_NUMBER: label.po_number,
            self.LOT_CODE: label.batch,
            self.QUANTITY: label.quantity,
        }
        return {name: value for name, value in fields.items() if value}

    def scan_receive_item(
        self,
        barcode_data,
        user,
        supplier=None,
        line_item=None,
        purchase_order=None,
        location=None,
        auto_allocate=True,
        **kwargs,
    ):
        """
        Receive a label on an order, for /api/barcode/po-receive/ and InvenTree's app.

        The mixin needs one supplier per plugin. SmartParts reads labels of all.
        """
        from .services import scan

        try:
            return scan.receive_by_label(
                user,
                barcode_data,
                supplier=supplier,
                purchase_order=purchase_order,
                line_item=line_item,
                location=location,
                book=auto_allocate,
            )
        except scan.ScanError as e:
            return {"error": str(e), "no_match": False}

    # ── URL Routing ──────────────────────────────────────────────────
    def setup_urls(self):
        """Define custom URL patterns for the plugin."""
        from . import (
            api,
            category_api,
            lists_api,
            mcp_tools,
            part_api,
            scan_api,
            status_api,
            views,
        )

        # InvenTree has loaded the current code of all plugins at this point
        mcp_tools.register()

        # ── Ensure /media/ is served even without reverse proxy (DEBUG=False) ──
        _ensure_media_url_served()

        # ── Ensure InvenTree global setting has browser UA for external image downloads ──
        _ensure_download_user_agent()

        # ── Ensure global barcode scanner script is injected into InvenTree web UI ──
        _ensure_global_scripts()

        return [
            # Pages of older versions, they lead to the page in InvenTree
            path("", views.page, name="dashboard"),
            path("settings/", views.page, name="settings"),
            path("parameters/", views.page, name="parameter-dashboard"),
            path("logs/", views.page, name="logs"),
            # Parts that are created in the background
            path("batch/status/<str:job_id>/", views.batch_status, name="batch-status"),
            # Status, tests and log
            path("api/v1/status/", status_api.Status.as_view(), name="api-v1-status"),
            path(
                "api/test-connection/<str:provider>/",
                views.test_connection,
                name="test-connection",
            ),
            path("api/requests/", views.api_requests, name="api-requests"),
            path("api/logs/", views.api_logs, name="api-logs"),
            path("api/logs/clear/", views.api_logs_clear, name="api-logs-clear"),
            # Lists in the Admin Center
            path(
                "api/v1/mapping-lists/",
                lists_api.MappingLists.as_view(),
                name="api-v1-mapping-lists",
            ),
            # ── External REST API – v1 ──────────────────────────────
            # Authenticate via: Authorization: Token <inventree-api-token>
            # or active InvenTree session.
            path("api/v1/import/", views.api_v1_import, name="api-v1-import"),
            path(
                "api/v1/raw-lookup/", views.api_v1_raw_lookup, name="api-v1-raw-lookup"
            ),
            path(
                "api/v1/direct-suppliers/",
                api.DirectSupplierList.as_view(),
                name="api-v1-direct-suppliers",
            ),
            path(
                "api/v1/direct-suppliers/<int:pk>/",
                api.DirectSupplierDetail.as_view(),
                name="api-v1-direct-supplier",
            ),
            path(
                "api/v1/direct-suppliers/<int:pk>/merge/",
                api.CompanyMerge.as_view(),
                name="api-v1-company-merge",
            ),
            path(
                "api/v1/bom-import/<int:pk>/",
                api.BomImport.as_view(),
                name="api-v1-bom-import",
            ),
            path(
                "api/v1/bom-check/<int:pk>/",
                api.BomCheck.as_view(),
                name="api-v1-bom-check",
            ),
            path(
                "api/v1/find-suppliers/<int:pk>/",
                api.FindSuppliers.as_view(),
                name="api-v1-find-suppliers",
            ),
            path(
                "api/v1/category-mapping/",
                category_api.CategoryMapping.as_view(),
                name="api-v1-category-mapping",
            ),
            path(
                "api/v1/part-lookup/",
                part_api.PartLookup.as_view(),
                name="api-v1-part-lookup",
            ),
            path(
                "api/v1/part-import/",
                part_api.PartImport.as_view(),
                name="api-v1-part-import",
            ),
            path(
                "api/v1/part-check/<int:pk>/",
                part_api.PartCheck.as_view(),
                name="api-v1-part-check",
            ),
            path(
                "api/v1/value-check/",
                part_api.ValueCheckStart.as_view(),
                name="api-v1-value-check",
            ),
            path(
                "api/v1/value-check/<int:pk>/",
                part_api.ValueCheckResult.as_view(),
                name="api-v1-value-check-result",
            ),
            path(
                "api/v1/receive-stock/<int:pk>/",
                part_api.ReceiveStock.as_view(),
                name="api-v1-receive-stock",
            ),
            # ── Scan menu ───────────────────────────────────────────────
            path("api/v1/scan/", scan_api.Scan.as_view(), name="api-v1-scan"),
            path(
                "api/v1/scan/search/",
                scan_api.ScanSearch.as_view(),
                name="api-v1-scan-search",
            ),
            path(
                "api/v1/scan/create/",
                scan_api.ScanCreate.as_view(),
                name="api-v1-scan-create",
            ),
            path(
                "api/v1/scan/book/",
                scan_api.ScanBook.as_view(),
                name="api-v1-scan-book",
            ),
            path(
                "api/v1/scan/print/",
                scan_api.ScanPrint.as_view(),
                name="api-v1-scan-print",
            ),
            path(
                "api/v1/scan/codes/",
                scan_api.ScanCodes.as_view(),
                name="api-v1-scan-codes",
            ),
            # ── Category Parameter Template API ─────────────────────────
            path(
                "api/category/parameters/",
                views.api_category_parameters,
                name="api-category-parameters",
            ),
            # ── Barcode API ─────────────────────────────────────────────
            path(
                "api/barcode/parse/",
                views.api_barcode_parse,
                name="api-barcode-parse",
            ),
            path(
                "api/barcode/lookup/",
                views.api_barcode_lookup,
                name="api-barcode-lookup",
            ),
        ]


def _serve_media(request, path, document_root=None):
    """Serve media files to users who are logged in."""
    from django.views.static import serve

    response = serve(request, path, document_root=document_root)
    if response.status_code != 200:
        return response
    # serve() also accepts other spellings, such as "//attachments/a.html"
    folder = posixpath.normpath(path).lstrip("/").split("/")[0].lower()
    content_type = response.get("Content-Type", "").split(";")[0]
    is_harmless = content_type == "application/pdf" or (
        content_type.startswith("image/") and "xml" not in content_type
    )
    if folder == "attachments" or not is_harmless:
        # An uploaded HTML or SVG file must not run as a page of InvenTree
        response["Content-Disposition"] = "attachment"
    return response


def _ensure_media_url_served():
    """
    Ensure InvenTree serves /media/ files even when running without a reverse proxy (DEBUG=False).
    InvenTree's default urls.py only adds static(MEDIA_URL) when settings.DEBUG=True.
    In standalone container setups without Nginx/Caddy, media requests otherwise fall through
    to the SPA catch-all and return index.html (causing broken image placeholders in the browser).
    """
    try:
        from django.conf import settings
        from django.urls import re_path, clear_url_caches
        import InvenTree.urls

        # Check if already in urlpatterns
        for p in InvenTree.urls.urlpatterns:
            if getattr(p, "pattern", None) and str(p.pattern).startswith(r"^media/"):
                return

        media_pattern = re_path(
            r"^media/(?P<path>.*)$",
            _serve_media,
            {"document_root": settings.MEDIA_ROOT},
        )
        InvenTree.urls.urlpatterns.insert(0, media_pattern)
        clear_url_caches()
        logger.info("SmartParts: Added media file serve route to root urlpatterns")
    except Exception as e:
        logger.warning(f"SmartParts: Could not ensure media route: {e}")


def _ensure_download_user_agent():
    """
    Ensure InvenTree's global setting INVENTREE_DOWNLOAD_FROM_URL_USER_AGENT is configured.
    When left blank, InvenTree uses Python-requests default User-Agent, which is blocked
    by distributors with bot protection (e.g. Mouser's Akamai firewall).
    """
    try:
        from common.models import InvenTreeSetting

        current_ua = InvenTreeSetting.get_setting(
            "INVENTREE_DOWNLOAD_FROM_URL_USER_AGENT", ""
        )
        if not current_ua:
            InvenTreeSetting.set_setting(
                "INVENTREE_DOWNLOAD_FROM_URL_USER_AGENT",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                None,
            )
            logger.info(
                "SmartParts: Configured INVENTREE_DOWNLOAD_FROM_URL_USER_AGENT for external image downloads"
            )
    except Exception as e:
        logger.warning(f"SmartParts: Could not set download user agent: {e}")


def _ensure_global_scripts():
    """
    Ensure InvenTree's web interface includes the scripts that SmartParts needs on every
    page: the barcode scanner, and the category in the import dialog.
    Appends the script tags to InvenTree's favicon.html template (which is included in <head>
    by both web/templates/web/index.html and base.html) so they are loaded across
    all routes in the web application.
    """
    try:
        import os
        from django.conf import settings

        tags = [
            f'<script type="module" src="/static/plugins/smartparts/inventree_smart_parts/ui/{name}.js"></script>'
            for name in ("scanner_global", "import_dialog")
        ]

        candidate_paths = []
        for tpl_cfg in getattr(settings, "TEMPLATES", []):
            for d in tpl_cfg.get("DIRS", []):
                candidate_paths.append(os.path.join(d, "favicon.html"))
        candidate_paths.append(
            "/home/inventree/src/backend/InvenTree/templates/favicon.html"
        )

        for fpath in candidate_paths:
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    content = f.read()
                missing = [tag for tag in tags if tag not in content]
                if missing:
                    with open(fpath, "a", encoding="utf-8") as f:
                        f.write("\n".join(["\n<!-- SmartParts -->", *missing, ""]))
                    logger.info(f"SmartParts: Injected global scripts into {fpath}")
                break
    except Exception as e:
        logger.warning(f"SmartParts: Could not ensure global scripts: {e}")


def _ensure_plugin_static_served():
    """
    Ensure InvenTree serves plugin static files under /static/plugins/smartparts/
    even in standalone container setups (DEBUG=False) where WhiteNoise or Nginx
    might not serve unversioned plugin assets.
    """
    try:
        import os
        from django.conf import settings
        from django.urls import re_path, clear_url_caches
        from django.views.static import serve
        import InvenTree.urls

        for p in InvenTree.urls.urlpatterns:
            if getattr(p, "pattern", None) and str(p.pattern).startswith(
                r"^static/plugins/smartparts/"
            ):
                return

        static_plugin_dir = os.path.join(
            getattr(settings, "STATIC_ROOT", ""), "plugins", "smartparts"
        )
        if not os.path.exists(static_plugin_dir):
            static_plugin_dir = os.path.join(os.path.dirname(__file__), "static")

        def _serve_plugin_static(request, path, document_root=None):
            resp = serve(request, path, document_root=document_root)
            resp["Access-Control-Allow-Origin"] = "*"
            return resp

        _serve_plugin_static.auth_exempt = True

        static_pattern = re_path(
            r"^static/plugins/smartparts/(?P<path>.*)$",
            _serve_plugin_static,
            {"document_root": static_plugin_dir},
        )
        InvenTree.urls.urlpatterns.insert(0, static_pattern)
        clear_url_caches()
        logger.info(
            f"SmartParts: Added static file serve route for {static_plugin_dir}"
        )
    except Exception as e:
        logger.warning(f"SmartParts: Could not ensure plugin static route: {e}")


# Configure media serving, plugin static serving, download UA, and global scanner script immediately on plugin module load
_ensure_media_url_served()
_ensure_plugin_static_served()
_ensure_download_user_agent()
_ensure_global_scripts()


# ── Category Template Resolution ─────────────────────────────────────────────


def get_resolved_category_templates(category) -> dict:
    """
    Return the effective set of ParameterTemplates for a given PartCategory,
    applying child-over-parent precedence across the full ancestor hierarchy.

    Traversal order: leaf category first, then successive parents up to the root.
    A template name seen at a deeper (child) level is never overwritten by a
    shallower (parent) level definition.

    Args:
        category: A ``PartCategory`` model instance (may be None).

    Returns:
        dict mapping ``str(template.template.name)`` →
        ``PartCategoryParameterTemplate`` instance.
        Returns ``{}`` when ``category`` is None or no templates are defined
        anywhere in the hierarchy.
    """
    if category is None:
        return {}

    try:
        from part.models import PartCategory, PartCategoryParameterTemplate

        # Support category as ID (int or str) or model instance
        if isinstance(category, (int, str)):
            try:
                category = PartCategory.objects.get(pk=int(category))
            except Exception:
                return {}

        if not hasattr(category, "get_ancestors"):
            return {}

        # get_ancestors(include_self=True) returns QuerySet ordered root → leaf.
        # We want leaf → root, so we reverse the list so that the child's entry
        # is inserted first and never overwritten by a parent entry.
        ancestors = list(category.get_ancestors(include_self=True))
        ancestors.reverse()  # leaf first

        resolved: dict = {}
        for anc in ancestors:
            # InvenTree PartCategoryParameterTemplate foreign key to ParameterTemplate is 'template'
            try:
                templates = PartCategoryParameterTemplate.objects.filter(
                    category=anc
                ).select_related("template")
            except Exception:
                templates = PartCategoryParameterTemplate.objects.filter(category=anc)

            for tpl in templates:
                template_obj = getattr(tpl, "template", None) or getattr(
                    tpl, "parameter_template", None
                )
                if template_obj and hasattr(template_obj, "name"):
                    name = template_obj.name
                    if name not in resolved:
                        # First (deepest) definition wins
                        resolved[name] = tpl

        return resolved

    except Exception as exc:
        logger.warning(
            f"SmartParts: get_resolved_category_templates failed for "
            f"category={getattr(category, 'pk', category)}: {exc}"
        )
        return {}
