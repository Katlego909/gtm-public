"""Parse a CSV of measured gap-metric values for bulk check-in.

Expected columns (header row required, case-insensitive): ``metric``,
``value`` and an optional ``note``. Parsing is pure: matching rows to gap
metrics and writing measurements happens in the view, through the same
``record_gap_measurement`` path as every other measurement source.
"""
import csv
import io
import math
from dataclasses import dataclass

MAX_UPLOAD_BYTES = 100 * 1024
MAX_ROWS = 100


@dataclass
class ParsedRow:
    line: int
    metric: str
    value: float
    note: str


class MeasurementCsvError(ValueError):
    """The file as a whole is unusable (as opposed to a single bad row)."""


def parse_value(raw):
    cleaned = (raw or '').strip().replace(',', '').replace('$', '').rstrip('%').strip()
    value = float(cleaned)  # ValueError on junk
    if not math.isfinite(value):
        raise ValueError(raw)
    return value


def parse_measurement_csv(uploaded_file):
    """Return ``(rows, row_errors)`` where each error is ``(line, message)``; raise MeasurementCsvError if the file
    itself cannot be used."""
    if uploaded_file.size > MAX_UPLOAD_BYTES:
        raise MeasurementCsvError(f"File is too large (limit {MAX_UPLOAD_BYTES // 1024} KB).")
    try:
        text = uploaded_file.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise MeasurementCsvError("File must be a UTF-8 encoded CSV.")

    reader = csv.DictReader(io.StringIO(text))
    fields = {(name or '').strip().lower(): name for name in (reader.fieldnames or [])}
    if 'metric' not in fields or 'value' not in fields:
        raise MeasurementCsvError("The first row must be a header with 'metric' and 'value' columns.")

    rows, errors = [], []
    for line, record in enumerate(reader, start=2):
        if line - 1 > MAX_ROWS:
            raise MeasurementCsvError(f"Too many rows (limit {MAX_ROWS}).")
        metric = (record.get(fields['metric']) or '').strip()
        raw_value = record.get(fields['value'])
        if not metric and not (raw_value or '').strip():
            continue  # blank line
        try:
            value = parse_value(raw_value)
        except ValueError:
            errors.append((line, f"Row {line}: '{(raw_value or '').strip()}' is not a number."))
            continue
        note = (record.get(fields['note']) or '').strip() if 'note' in fields else ''
        rows.append(ParsedRow(line=line, metric=metric, value=value, note=note))
    return rows, errors
