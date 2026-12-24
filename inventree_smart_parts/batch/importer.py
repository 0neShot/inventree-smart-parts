"""
Batch Importer
==============
Processes Excel/CSV files containing MPNs for bulk part creation.
jobs.py runs the rows in the background.
"""

import csv
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional
from dataclasses import dataclass

logger = logging.getLogger("inventree_smart_parts.batch")


@dataclass
class BatchRowResult:
    """Result for a single row in the batch."""

    row_number: int = 0
    mpn: str = ""
    status: str = ""  # 'success', 'error', 'skipped', 'duplicate'
    action: str = ""  # 'created', 'updated', 'skipped'
    part_id: Optional[int] = None
    part_name: str = ""
    message: str = ""
    error: str = ""


def parse_upload_file(file_obj):
    """
    Parse an uploaded Excel or CSV file into a list of row dicts.

    Returns:
        Tuple of (rows, assembly_metadata) where:
          - rows is List[Dict[str, str]] with normalized column names
          - assembly_metadata is Dict[str, str] with keys 'name', 'description', 'revision'
            (populated for Altium CSVs; all empty-string for Excel/standard CSVs)
    """
    filename = getattr(file_obj, "name", "unknown")

    if filename.endswith((".xlsx", ".xls")):
        return _parse_excel(file_obj), {"name": "", "description": "", "revision": ""}
    elif filename.endswith(".csv"):
        return _parse_csv(file_obj)
    else:
        raise ValueError(f"Unsupported file format: {filename}. Use .xlsx or .csv")


def _parse_excel(file_obj) -> List[Dict[str, str]]:
    """Parse an Excel file using openpyxl."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ImportError(
            "openpyxl is required for Excel import. "
            "Add 'openpyxl' to plugins.txt and restart."
        )

    wb = load_workbook(file_obj, read_only=True, data_only=True)
    ws = wb.active

    rows_iter = ws.iter_rows(values_only=True)

    # First row = headers
    header_row = next(rows_iter, None)
    if not header_row:
        raise ValueError("Excel file is empty")

    headers = [str(h).strip() if h else "" for h in header_row]
    normalized_headers = _normalize_headers(headers)

    if "mpn" not in normalized_headers:
        raise ValueError(f"No 'MPN' column found. Available columns: {headers}")

    results = []
    for row_values in rows_iter:
        row_dict = {}
        for i, val in enumerate(row_values):
            if i < len(normalized_headers):
                key = normalized_headers[i]
                row_dict[key] = str(val).strip() if val else ""

        # Skip empty rows
        if row_dict.get("mpn", "").strip():
            results.append(row_dict)

    wb.close()
    return results


def _parse_csv(file_obj):
    """Parse a CSV file, with automatic Altium BOM detection.

    Uses the unified BomParser for Altium-format CSVs, which handles
    header sniffing, metadata interception, and row sanitisation in a
    single pass.

    Returns:
        Tuple of (rows, assembly_metadata).
    """
    content = file_obj.read()
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig")  # Handle BOM

    reader = csv.DictReader(io.StringIO(content))

    if not reader.fieldnames:
        raise ValueError("CSV file is empty or has no headers")

    original_headers = list(reader.fieldnames)

    # ── Auto-detect Altium BOM format ──────────────────────────────
    from .altium_parser import is_altium_bom, BomParser

    if is_altium_bom(original_headers):
        # Unified parser: sniff columns, intercept metadata, filter rows
        parser = BomParser(original_headers)
        all_raw_rows = [dict(row) for row in reader]

        cm = parser.column_map
        logger.info(
            f"Altium BOM detected. "
            f"MPN col: '{cm.mpn_col}' "
            f"({'clean' if cm.mpn_clean else 'combined'}), "
            f"Mfr col: '{cm.mfr_col}', "
            f"Qty col: '{cm.qty_col}'"
        )

        bom_items, assembly_metadata = parser.parse_all(all_raw_rows)
        return bom_items, assembly_metadata

    # ── Fallback: generic CSV with normalised headers ──────────────
    assembly_metadata = {"name": "", "description": "", "revision": ""}
    results = []
    for row in reader:
        normalized_row = {}
        for h in original_headers:
            norm_key = _normalize_header(h)
            val = row.get(h, "")
            normalized_row[norm_key] = val.strip() if val else ""

        if normalized_row.get("mpn", "").strip():
            results.append(normalized_row)

    return results, assembly_metadata


def _normalize_headers(headers: List[str]) -> List[str]:
    """Normalize column headers to standard keys."""
    return [_normalize_header(h) for h in headers]


def _normalize_header(header: str) -> str:
    """Normalize a single header string."""
    h = header.lower().strip()
    mappings = {
        "mpn": "mpn",
        "manufacturer part number": "mpn",
        "herstellerteilenummer": "mpn",
        "teilenummer": "mpn",
        "part number": "mpn",
        "mfr part": "mpn",
        "manufacturer": "manufacturer",
        "hersteller": "manufacturer",
        "mfr": "manufacturer",
        "category": "category",
        "kategorie": "category",
        "description": "description",
        "beschreibung": "description",
        "quantity": "quantity",
        "menge": "quantity",
        "qty": "quantity",
        "anzahl": "quantity",
        "location": "location",
        "lagerort": "location",
        # Altium-specific columns
        "name": "name",
        "designator": "designator",
        "price": "price",
    }
    return mappings.get(h, h)


class SearchAhead:
    """
    Searches the next rows while a row is saved.

    Only the searches run at the same time. The parts are created one after the other,
    so that a part which is in the file twice is still found the second time.
    """

    ROWS = 5

    def __init__(self, plugin):
        from ..services.part_search import SOURCES

        self._plugin = plugin
        self._pool = ThreadPoolExecutor(self.ROWS * len(SOURCES))
        self._started = {}  # by the index of the row
        self._next = 0  # the first row that was not looked at

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._pool.shutdown(cancel_futures=True)

    def start(self, rows: List[Dict[str, str]], index: int) -> None:
        """Start the search for this row and the next ones, where one is needed."""
        from ..services.duplicate_checker import check_duplicate
        from ..services.part_search import start_search

        update_existing = self._plugin.get_setting("DUPLICATE_ACTION") == "update"
        mpns = [str(row.get("mpn") or "").strip() for row in rows]
        first, self._next = max(self._next, index), index + self.ROWS
        for number in range(first, min(self._next, len(rows))):
            mpn, manufacturer = mpns[number], _manufacturer(rows[number])
            if not mpn or mpn.lower() in [m.lower() for m in mpns[:number]]:
                continue  # the second time it exists
            duplicate = check_duplicate(mpn, manufacturer)
            if not _is_left_alone(duplicate, rows[number], update_existing):
                self._started[number] = start_search(
                    self._plugin, mpn, self._pool, manufacturer
                )

    def is_started(self, index: int) -> bool:
        return index in self._started

    def take(self, index: int):
        """Return the search for the row, or None if it was not started."""
        return self._started.pop(index, None)


def _manufacturer(row: Dict[str, str]) -> str:
    return str(row.get("manufacturer") or "").strip()


def _is_left_alone(duplicate, row: Dict[str, str], update_existing: bool) -> bool:
    """Tell if the part exists and the row does not change it."""
    if duplicate.other_manufacturer:
        return not row.get("separate_part")
    return duplicate.is_duplicate and not update_existing


def _process_single_row(
    row: Dict[str, str],
    row_number: int,
    plugin_instance,
    user=None,
    started=None,
) -> BatchRowResult:
    """
    Process a single batch row: search APIs → merge → check dups → create.

    With `started`, the search is already running, see SearchAhead.
    """
    from ..services.duplicate_checker import check_duplicate
    from ..services.part_creator import create_part_from_data
    from ..services.part_search import (
        describe_choice,
        describe_similar,
        find_part,
        is_ready,
        match_category,
    )

    mpn = row.get("mpn", "").strip()
    result = BatchRowResult(row_number=row_number, mpn=mpn)

    if not mpn:
        result.status = "skipped"
        result.message = "Empty MPN"
        return result

    # ── Step 1: Check duplicates ──
    update_existing = plugin_instance.get_setting("DUPLICATE_ACTION") == "update"
    manufacturer = _manufacturer(row)
    duplicate = check_duplicate(mpn, manufacturer)
    if _is_left_alone(duplicate, row, update_existing):
        # Saves the search
        result.status = "duplicate"
        result.message = f"Duplicate: exists as '{duplicate.existing_part_name}'"
        if duplicate.other_manufacturer:
            result.message = (
                f"'{duplicate.existing_part_name}' from "
                f"{duplicate.existing_manufacturer} has the same MPN. Create the one "
                f"from {manufacturer} in the import dialog or the editor, if you want "
                f"a separate part."
            )
        result.part_id = duplicate.existing_part_id
        return result

    # ── Step 2: Search the distributors ──
    merged, sources, similar = find_part(plugin_instance, mpn, manufacturer, started)
    if not merged:
        # One that is not set up says nothing about the part
        ready = {k: v for k, v in sources.items() if is_ready(plugin_instance, k)}
        errors = [f"{k}: {v}" for k, v in ready.items() if isinstance(v, str)]
        problem = (
            "No results from any distributor"
            if ready
            else "No distributor is set up, see the settings of SmartParts"
        )
        if similar:
            problem = describe_similar(similar, mpn, manufacturer)
        result.status = "error"
        result.error = "; ".join([problem, *errors])
        return result

    if row.get("description"):
        merged.description = row["description"]

    # ── Step 3: Map category ──
    category = match_category(plugin_instance, row.get("category") or merged.category)

    # ── Step 4: Create part ──
    creation = create_part_from_data(
        part_data=merged,
        category_id=category["id"] if category else None,
        update_existing=update_existing,
        user=user,
        separate_part=bool(row.get("separate_part")),
    )

    result.status = "success" if creation.success else "error"
    result.action = creation.action
    result.part_id = creation.part_id
    result.part_name = creation.part_name
    result.message = creation.message
    if creation.action == "created" and (choice := describe_choice(category)):
        result.message += f" Category not certain: {choice}."
    if creation.action == "skipped":
        # The row can hold a supplier number, and the MPN that was found exists
        result.status = "duplicate"
    elif creation.errors:
        result.error = "; ".join(creation.errors)

    return result
