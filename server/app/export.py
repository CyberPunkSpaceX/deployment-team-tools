"""Turn rows into an .xlsx that Excel opens without complaining."""
import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

COLUMNS = [
    ("ID", "id"),
    ("Scanned (UTC)", "created_at"),
    ("Batch", "batch_id"),
    ("Location", "location"),
    ("Model", "model"),
    ("Part number", "part_number"),
    ("Serial", "serial"),
    ("MAC", "mac"),
    ("UPC/EAN", "upc"),
    ("Other codes", "other"),
    ("Notes", "notes"),
    ("Source", "source"),
    ("Duplicate?", "duplicate"),
]
TEXT_COLS = {"serial", "mac", "upc", "part_number", "model"}


def _cell(item: dict, key: str):
    v = item.get(key, "")
    if key == "other":
        return "; ".join(f"{o.get('label') or o.get('kind') or 'code'}: {o.get('value', '')}" for o in (v or []))
    if key == "duplicate":
        return "YES" if v else ""
    if key == "created_at" and v:
        return v.replace("T", " ").replace("+00:00", "")
    return "" if v is None else v


def build_xlsx(items: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Scans"
    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for it in items:
        ws.append([_cell(it, key) for _, key in COLUMNS])
    # Serials/MACs/UPCs stay text so Excel doesn't "helpfully" turn 000123 into 123 or 1.23E+11
    for idx, (_, key) in enumerate(COLUMNS, start=1):
        if key in TEXT_COLS:
            for (cell,) in ws.iter_rows(min_row=2, min_col=idx, max_col=idx):
                cell.number_format = "@"
    for i, (title, key) in enumerate(COLUMNS, start=1):
        width = max([len(title)] + [len(str(_cell(it, key))) for it in items[:500]]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(width, 60)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
