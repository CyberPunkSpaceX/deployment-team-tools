"""Printable labels for scanned gear: model, serial, MAC and a QR code, as a PDF.

Layouts:
  letter-30   Avery 5160 / 8160 on US Letter: 3 x 10, 2.625" x 1"
  a4-21       Avery L7160 on A4: 3 x 7, 63.5 x 38.1 mm
  roll-62x29  One label per page, 62 x 29 mm (Brother QL DK-11209 and friends)
  roll-2x1    One label per page, 2" x 1" (Zebra/Dymo-style thermal rolls)

Print at 100% / "actual size". "Fit to page" is how labels end up on the table instead of on the AP.
"""
import io

import qrcode
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.units import inch, mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

LAYOUTS = {
    # name: (page size, cols, rows, label w, label h, left margin, top margin, h pitch, v pitch)
    "letter-30": (LETTER, 3, 10, 2.625 * inch, 1 * inch, 0.1875 * inch, 0.5 * inch, 2.75 * inch, 1 * inch),
    "a4-21": (A4, 3, 7, 63.5 * mm, 38.1 * mm, 7.2 * mm, 15.15 * mm, 66.04 * mm, 38.1 * mm),
    "roll-62x29": ((62 * mm, 29 * mm), 1, 1, 62 * mm, 29 * mm, 0, 0, 0, 0),
    "roll-2x1": ((2 * inch, 1 * inch), 1, 1, 2 * inch, 1 * inch, 0, 0, 0, 0),
}
LAYOUT_NAMES = {
    "letter-30": "Avery 5160 sheet (US Letter, 30 per page)",
    "a4-21": "Avery L7160 sheet (A4, 21 per page)",
    "roll-62x29": "Label printer roll 62 x 29 mm",
    "roll-2x1": "Label printer roll 2\" x 1\"",
}


def _qr(data: str):
    q = qrcode.QRCode(border=1, box_size=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(data)
    q.make(fit=True)
    b = io.BytesIO()
    q.make_image(fill_color="black", back_color="white").save(b)
    b.seek(0)
    return ImageReader(b)


def _fit(text: str, font: str, size: float, width: float) -> str:
    """Trim with an ellipsis until it fits; labels don't do word wrap gracefully."""
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text + "…"


def _label(c: canvas.Canvas, x: float, y: float, w: float, h: float, it: dict, header: str, qr: bool) -> None:
    pad = min(w, h) * 0.07
    qside = min(h - 2 * pad, w * 0.3) if qr and (it.get("serial") or it.get("mac")) else 0
    if qside:
        c.drawImage(_qr("\n".join(x for x in (it.get("serial"), it.get("mac"), it.get("model")) if x)),
                    x + w - pad - qside, y + pad, qside, qside)
    tw = w - 2 * pad - (qside + pad if qside else 0)
    lines = []
    title = " · ".join(v for v in (header, it.get("room") or "") if v)
    if title:
        lines.append(("Helvetica", title))
    lines.append(("Helvetica-Bold", it.get("model") or it.get("part_number") or "Device"))
    if it.get("serial"):
        lines.append(("Courier-Bold", f"S/N {it['serial']}"))
    if it.get("mac"):
        lines.append(("Courier", it["mac"]))
    size = min(11.0, (h - 2 * pad) / (len(lines) * 1.25))
    # Serial and MAC must never be cut off: shrink the font until the longest of them fits.
    for font, text in lines:
        if font.startswith("Courier"):
            size = min(size, tw / max(1.0, stringWidth(text, font, 1)))
    ty = y + h - pad - size
    for font, text in lines:
        c.setFont(font, size)
        c.drawString(x + pad, ty, _fit(text, font, size, tw))   # only header/model can get an ellipsis
        ty -= size * 1.25


def build_labels(items: list[dict], layout: str = "letter-30", header: str = "", qr: bool = True,
                 skip: int = 0, outline: bool = False) -> bytes:
    """skip = labels already used on the first sheet (reuse half-eaten sheets, save the trees)."""
    if layout not in LAYOUTS:
        raise ValueError(f"Unknown layout. Pick one of: {', '.join(LAYOUTS)}")
    page, cols, rows, lw, lh, left, top, hp, vp = LAYOUTS[layout]
    per = cols * rows
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=page)
    c.setTitle("Device labels")
    slots = [None] * (max(0, min(skip, per - 1)) if per > 1 else 0) + list(items)
    for i, it in enumerate(slots):
        n = i % per
        if i and n == 0:
            c.showPage()
        if it is None:
            continue
        col, row = n % cols, n // cols
        x = left + col * hp
        y = page[1] - top - row * vp - lh if per > 1 else 0
        if outline:
            c.setLineWidth(0.3)
            c.setStrokeGray(0.75)
            c.rect(x, y, lw, lh)
        _label(c, x, y, lw, lh, it, header, qr)
    if not slots:
        c.setFont("Helvetica", 12)
        c.drawString(20, page[1] - 40, "No devices selected.")
    c.save()
    return buf.getvalue()
