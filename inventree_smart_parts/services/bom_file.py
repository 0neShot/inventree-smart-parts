"""
Reads the lines of a BOM file, for example from Altium.

A line is a component of the board. Lines without an MPN are kept, because someone
has to decide what they are. Only MPN, designator and description are needed, the
distributors know the rest.

Every program names its columns differently. What is read here is a suggestion: the
user sees it, and can choose other columns or correct a line. A line says so in
`doubt` if its MPN is not simply what the file says.
"""

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ..batch.altium_parser import (
    _JUNK_VALUES,
    _build_column_map,
    _clean,
    _is_name,
    clean_manufacturer,
    extract_manufacturer_and_mpn,
)

# Some templates have a title block above the header
MAX_HEADER_ROW = 30

FIELDS = ("mpn", "manufacturer", "references", "amount", "description")


@dataclass
class Line:
    mpn: str = ""
    manufacturer: str = ""
    description: str = ""
    amount: str = ""  # as in the file if it is not a number, such as "10 cm"
    references: list = field(default_factory=list)
    rows: list = field(default_factory=list)  # their numbers, to correct them
    doubt: str = ""
    # The user agreed to a new part, although another manufacturer has the same MPN
    separate_part: bool = False

    def add(self, other: "Line") -> None:
        """Take over a line for the same part. Both amounts must be numbers."""
        self.amount = _text(number(self.amount) + number(other.amount))
        self.references += other.references
        self.rows += other.rows
        self.doubt = self.doubt or other.doubt
        self.separate_part = self.separate_part or other.separate_part


@dataclass
class Bom:
    headers: list
    columns: dict  # {one of FIELDS: header, or "" if there is none}
    lines: list
    skipped: int  # rows that are no component


def read(name: str, content: bytes, columns: dict = None, edits: dict = None) -> Bom:
    """
    Read the file.

    Args:
        columns: What the user chose instead of the columns that were recognised
        edits:   {row number: {"mpn": ..., "manufacturer": ...}} from the user, also
                 "separate_part": "yes"

    Raises ValueError with a reason for the user if the file cannot be used.
    """
    if name.lower().endswith(".xlsx"):
        tables = [_read_excel(content)]
    elif name.lower().endswith((".csv", ".txt")):
        text = _decode(content)
        tables = [_read_csv(text, delimiter) for delimiter in ",;\t|"]
    else:
        raise ValueError("Please use a .csv or .xlsx file")

    found = [header for header in map(_find_header, tables) if header]
    if not found:
        raise ValueError(
            "The file has no table. It needs a row with the names of its columns, "
            "for example 'Manufacturer Part Number', 'Designator' and 'Quantity'."
        )
    recognised, headers, rows = max(
        found, key=lambda item: (_width(item[0]), len(item[1]))
    )
    for key, header in (columns or {}).items():
        if key not in FIELDS or (header and header not in headers):
            raise ValueError(f"There is no column '{header}' for '{key}'")
        recognised[key] = header

    lines = _read_lines(recognised, headers, rows, edits or {})
    kept = [
        line
        for line in lines
        if line.mpn or line.references or str(line.rows[0]) in (edits or {})
    ]
    # Altium starts with a row for the bare board
    return Bom(headers, recognised, _merge(kept), len(lines) - len(kept))


def _read_csv(text: str, delimiter: str) -> list:
    # Every kind of line end becomes "\n", older programs on a Mac write only "\r"
    lines = io.StringIO(text, newline=None)
    try:
        return list(csv.reader(lines, delimiter=delimiter))
    except csv.Error:
        return []  # for example a cell that never ends


def _read_excel(content: bytes) -> list:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise ValueError("The file is not a readable Excel file") from None
    return [
        ["" if value is None else str(value) for value in row]
        for row in workbook.active.iter_rows(values_only=True)
    ]


def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = content.decode("utf-16", errors="replace")
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")
    return text.replace("\0", "")  # PostgreSQL cannot save it


# ═══════════════════════════════════════════════════════════════════
#  Columns
# ═══════════════════════════════════════════════════════════════════


def _find_header(table: list):
    """
    Return the columns, all headers and the rows below, or None if it is no table.

    If no names are known, the widest row is the header and the user has to say what
    its columns are.
    """
    best = None
    for index, row in enumerate(table[:MAX_HEADER_ROW]):
        headers = _unique([value.strip() for value in row])
        names = _build_column_map(headers)
        columns = {
            "mpn": names.mpn_col or "",
            "manufacturer": names.mfr_col or "",
            "references": names.desig_col or "",
            "amount": names.qty_col or "",
            "description": names.desc_col or names.name_col or "",
        }
        rank = (_width(columns) > 1, sum(map(bool, headers)))
        if rank[1] > 1 and (best is None or rank > best[0]):
            best = rank, columns, headers, index
        if rank[0]:
            break
    if best is None:
        return None
    _, columns, headers, index = best
    rows = [dict(zip(headers, values)) for values in table[index + 1 :]]
    rows = [row for row in rows if any(row.values())]
    return columns, list(filter(None, headers)), rows


def _unique(headers: list) -> list:
    """Number the columns that have the same name, so that each can be chosen."""
    result = []
    for header in headers:
        name, copy = header, 2
        while header and name in result:
            name, copy = f"{header} ({copy})", copy + 1
        result.append(name)
    return result


def _width(columns: dict) -> int:
    return sum(bool(header) for header in columns.values())


def _related_column(headers: list, rows: list, column: str, ends_with: bool) -> str:
    """
    Find the column that says the same as this one, with or without a manufacturer.

    Altium often has "Murata GRM155" in one column and "GRM155" in another. The two
    prove each other, so nothing has to be guessed.

    Args:
        ends_with: True to find the column with the MPN only, False to find the one
                   with the manufacturer
    """

    def agree(row, other) -> bool:
        long, short = _get(row, column), _get(row, other)
        if not ends_with:
            long, short = short, long
        return _prefix(long, short) is not None

    best, best_share = "", 0.6
    for other in headers:
        both = [row for row in rows if _get(row, column) and _get(row, other)]
        if other == column or not both:
            continue
        share = sum(agree(row, other) for row in both) / len(both)
        if share >= best_share:
            best, best_share = other, share
    return best


def _prefix(text: str, mpn: str):
    """Return the manufacturer in "Murata GRM155" for "GRM155", None if it is none."""
    if not text.lower().endswith(f" {mpn.lower()}"):
        return None
    name = text[: -len(mpn)].strip()
    return clean_manufacturer(name) if _is_name(name) else None


# ═══════════════════════════════════════════════════════════════════
#  Lines
# ═══════════════════════════════════════════════════════════════════


def _read_lines(columns: dict, headers: list, rows: list, edits: dict) -> list:
    bare = combined = ""
    if columns["mpn"]:
        bare = _related_column(headers, rows, columns["mpn"], True)
        combined = _related_column(headers, rows, columns["mpn"], False)

    lines = []
    for position, row in enumerate(rows, start=1):
        references = _get(row, columns["references"]).replace(";", ",").split(",")
        references = [item.strip() for item in references if item.strip()]
        amount = _get(row, columns["amount"]) or str(len(references) or 1)
        parsed = number(amount)
        line = Line(
            description=_get(row, columns["description"]),
            amount=amount if parsed is None else _text(parsed),
            references=references,
            rows=[position],
        )
        _read_part(line, row, columns, bare, combined)
        edit = edits.get(str(position))
        if edit:
            line.mpn = edit.get("mpn", line.mpn).strip()
            line.manufacturer = edit.get("manufacturer", line.manufacturer).strip()
            line.separate_part = edit.get("separate_part", "").lower() == "yes"
            if "mpn" in edit or "manufacturer" in edit:
                line.doubt = ""
        lines.append(line)
    return lines


def _read_part(line: Line, row: dict, columns: dict, bare: str, combined: str) -> None:
    """Set MPN and manufacturer."""
    text, other = _get(row, columns["mpn"]), _get(row, bare)
    if other and (not text or text == other or _prefix(text, other) is not None):
        line.mpn = other
        line.manufacturer = _prefix(text, other) or ""
        if not text:
            line.doubt = f"'{columns['mpn']}' is empty, so this is from '{bare}'."
    else:
        line.manufacturer, line.mpn = extract_manufacturer_and_mpn(text)
        if line.manufacturer:
            line.doubt = f"The file says '{text}'."
        elif combined:
            line.manufacturer = _prefix(_get(row, combined), text) or ""
    line.manufacturer = _get(row, columns["manufacturer"]) or line.manufacturer


def _get(row: dict, column: str) -> str:
    value = _clean(row.get(column) or "") if column else ""
    return "" if value.lower() in _JUNK_VALUES else value


def _merge(lines: list) -> list:
    """Make one line of those for the same part."""
    merged = []
    for line in lines:
        same = next((other for other in merged if _is_same(line, other)), None)
        if same:
            same.add(line)
        else:
            merged.append(line)
    return merged


def _is_same(line: Line, other: Line) -> bool:
    return (
        bool(line.mpn)
        and line.mpn.lower() == other.mpn.lower()
        and line.manufacturer.lower() == other.manufacturer.lower()
        and number(line.amount) is not None
        and number(other.amount) is not None
    )


def number(text: str):
    """Return the Decimal, or None if the text is no plain number."""
    try:
        value = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None
    # "1E999999" would be a text with a million digits
    is_usable = value.is_finite() and abs(value.adjusted()) < 20
    return value if is_usable else None


def _text(value: Decimal) -> str:
    return f"{value.normalize():f}"
