import csv
import io
import re
from datetime import date
from decimal import Decimal
# Cells starting with one of these are interpreted as formulas by Excel/Sheets.
DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    """Text cell safe against CSV formula injection (prefix with a quote)."""
    text = str(value)
    if text.startswith(DANGEROUS_PREFIXES):
        return "'" + text
    return text

IMPORT_HEADER = ["date", "amount", "description"]
MAX_FILE_SIZE = 1024 * 1024  # 1 MB
MAX_ROWS = 1000
MAX_ROW_ERRORS_SHOWN = 50
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
AMOUNT_RE = re.compile(r"^\d{1,10}(\.\d{1,2})?$")  # fits max_digits=12, decimal_places=2


class CSVFileError(Exception):
    """The file itself is unusable (extension, size, encoding, header, too many rows)."""


def _validate_row(record):
    """Return (clean_row, None) or (None, error_message)."""
    if len(record) != 3:
        return None, (
            f"Expected 3 columns (date, amount, description), found {len(record)}."
        )
    raw_date, raw_amount, raw_description = (cell.strip() for cell in record)
    problems = []

    parsed_date = None
    if not DATE_RE.match(raw_date):
        problems.append("Date must be YYYY-MM-DD.")
    else:
        try:
            parsed_date = date.fromisoformat(raw_date)
        except ValueError:
            problems.append("Date is not a valid calendar date.")

    amount = None
    if not AMOUNT_RE.match(raw_amount):
        problems.append(
            "Amount must be a positive number with a dot and at most 2 decimals (e.g. 12.50)."
        )
    else:
        amount = Decimal(raw_amount)
        if amount <= 0:
            problems.append("Amount must be greater than 0.")

    if len(raw_description) > 200:
        problems.append("Description is longer than 200 characters.")

    if problems:
        return None, " ".join(problems)
    return {"date": parsed_date, "amount": amount, "description": raw_description}, None


def parse_transactions_csv(uploaded):
    """Validate EVERY row of an uploaded CSV.

    Returns (rows, row_errors, errors_count):
    - rows: list of {"date", "amount", "description"} (to use only if errors_count == 0)
    - row_errors: list of {"row": file line number, "message": str}, at most 50
    - errors_count: number of invalid rows
    Raises CSVFileError for file-level problems.
    """
    if not uploaded.name.lower().endswith(".csv"):
        raise CSVFileError("The file must have the .csv extension.")
    if uploaded.size > MAX_FILE_SIZE:
        raise CSVFileError("The file is larger than 1 MB.")
    try:
        text = uploaded.read().decode("utf-8-sig")  # accepts a BOM
    except UnicodeDecodeError:
        raise CSVFileError("The file must be encoded in UTF-8.")

    rows, row_errors, errors_count, data_rows = [], [], 0, 0
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader, None)
        if header is None or [h.strip() for h in header] != IMPORT_HEADER:
            raise CSVFileError(
                "The first row must be exactly: date,amount,description "
                "(comma-separated)."
            )
        while True:
            line = reader.line_num + 1  # file line where this record starts
            try:
                record = next(reader)
            except StopIteration:
                break
            if not record or all(not cell.strip() for cell in record):
                continue  # blank line
            data_rows += 1
            if data_rows > MAX_ROWS:
                raise CSVFileError(f"The file has more than {MAX_ROWS} rows.")
            clean_row, message = _validate_row(record)
            if message:
                errors_count += 1
                if len(row_errors) < MAX_ROW_ERRORS_SHOWN:
                    row_errors.append({"row": line, "message": message})
            else:
                rows.append(clean_row)
    except csv.Error as exc:
        raise CSVFileError(f"The file is not a valid CSV ({exc}).")

    if data_rows == 0:
        raise CSVFileError("The file has no data rows.")
    return rows, row_errors, errors_count