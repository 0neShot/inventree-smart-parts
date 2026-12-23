"""
Reads the lines of a BOM file, for example from Altium.

A line is a component of the board. Lines without an MPN are kept, because someone
has to decide what they are. Only MPN, designator and description are needed, the
distributors know the rest.
"""

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ..batch.altium_parser import (
    _JUNK_VALUES,
    _build_column_map,
    _clean,
    extract_manufacturer_and_mpn,
)

# Some templates have a title block above the header
MAX_HEADER_ROW = 30


@dataclass
class Line:
    mpn: str = ""
    manufacturer: str = ""
    description: str = ""
    amount: str = ""  # as in the file if it is not a number, such as "10 cm"
    references: list = field(default_factory=list)


def read(name: str, content: bytes) -> tuple:
    """
    Return the lines of the file, and how many rows are no component.

    Raises ValueError with a reason for the user if the file cannot be used.
    """
    if name.lower().endswith(".xlsx"):
        tables = [_read_excel(content)]
    elif name.lower().endswith((".csv", ".txt")):
        text = _decode(content)
        tables = [
            list(csv.reader(io.StringIO(text), delimiter=delimiter))
            for delimiter in ",;\t|"
        ]
    else:
        raise ValueError("Please use a .csv or .xlsx file")

    found = [header for header in map(_find_header, tables) if header]
    if not found:
        raise ValueError(
            "No column with the MPN found. Name it for example "
            "'Manufacturer Part Number', and add 'Designator' or 'Quantity'."
        )
    columns, rows = max(found, key=lambda header: _width(header[0]))
    return _read_lines(columns, rows)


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
        return content.decode("utf-16")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _find_header(table: list):
    """Return the columns and the rows below the header, or None without a header."""
    for index, row in enumerate(table[:MAX_HEADER_ROW]):
        columns = _build_column_map(row)
        if columns.mpn_col and (columns.desig_col or columns.qty_col):
            return columns, [
                dict(zip(row, values)) for values in table[index + 1 :] if any(values)
            ]
    return None


def _width(columns) -> int:
    return sum(
        bool(column)
        for column in (
            columns.mpn_col,
            columns.mfr_col,
            columns.qty_col,
            columns.desc_col,
            columns.desig_col,
        )
    )


def _read_lines(columns, rows: list) -> tuple:
    lines, skipped = [], 0
    for row in rows:
        line = _read_line(columns, row)
        # Altium starts with a row for the bare board
        if not line.mpn and not line.references:
            skipped += 1
            continue
        same = next((other for other in lines if _is_same(line, other)), None)
        if same:
            same.amount = _text(_number(same.amount) + _number(line.amount))
            same.references += line.references
        else:
            lines.append(line)
    return lines, skipped


def _read_line(columns, row: dict) -> Line:
    def get(column) -> str:
        value = _clean(row.get(column) or "") if column else ""
        return "" if value.lower() in _JUNK_VALUES else value

    mpn, manufacturer = get(columns.mpn_col), get(columns.mfr_col)
    if not columns.mpn_clean:
        prefix, mpn = extract_manufacturer_and_mpn(mpn)
        manufacturer = manufacturer or prefix
    references = get(columns.desig_col).replace(";", ",").split(",")
    references = [item.strip() for item in references if item.strip()]
    amount = get(columns.qty_col) or str(len(references) or 1)
    number = _number(amount)
    return Line(
        mpn=mpn,
        manufacturer=manufacturer,
        description=get(columns.desc_col) or get(columns.name_col),
        amount=amount if number is None else _text(number),
        references=references,
    )


def _is_same(line: Line, other: Line) -> bool:
    return (
        bool(line.mpn)
        and line.mpn.lower() == other.mpn.lower()
        and line.manufacturer.lower() == other.manufacturer.lower()
        and _number(line.amount) is not None
        and _number(other.amount) is not None
    )


def _number(text: str):
    try:
        number = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _text(number: Decimal) -> str:
    return f"{number.normalize():f}"
