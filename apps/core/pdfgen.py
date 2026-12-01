"""Generate small original PDF documents (Горизонт's own demo material) with an outline (chapters)."""
import io
import os

from reportlab.lib.pagesizes import A5
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")
_registered = False


def _fonts():
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("EVSans", os.path.join(FONT_DIR, "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("EVSans-Bold", os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")))
        _registered = True


def _wrap(text, font, size, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if pdfmetrics.stringWidth(trial, font, size) <= width:
            line = trial
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def build_pdf(title, subtitle, chapters, footer="Горизонт"):
    """chapters: [(heading, [paragraph, ...]), ...] -> PDF bytes with bookmarks for each chapter."""
    _fonts()
    buf = io.BytesIO()
    w, h = A5
    c = canvas.Canvas(buf, pagesize=A5)
    c.setTitle(title)
    c.setAuthor(footer)
    margin, width = 16 * mm, w - 32 * mm
    # cover
    c.setFillColorRGB(0.12, 0.11, 0.29)
    c.rect(0, 0, w, h, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("EVSans-Bold", 20)
    y = h - 60 * mm
    for line in _wrap(title, "EVSans-Bold", 20, width):
        c.drawString(margin, y, line)
        y -= 26
    c.setFont("EVSans", 11)
    for line in _wrap(subtitle, "EVSans", 11, width):
        y -= 16
        c.drawString(margin, y, line)
    c.setFont("EVSans", 8)
    c.drawString(margin, 14 * mm, footer)
    c.showPage()
    page = 2
    for idx, (heading, paragraphs) in enumerate(chapters, start=1):
        key = f"ch{idx}"
        c.bookmarkPage(key)
        c.addOutlineEntry(heading, key, level=0)
        y = h - 22 * mm
        c.setFont("EVSans-Bold", 14)
        for line in _wrap(heading, "EVSans-Bold", 14, width):
            c.drawString(margin, y, line)
            y -= 20
        y -= 6
        c.setFont("EVSans", 10)
        for para in paragraphs:
            for line in _wrap(para, "EVSans", 10, width):
                if y < 22 * mm:
                    c.setFont("EVSans", 7)
                    c.drawRightString(w - margin, 10 * mm, str(page))
                    c.showPage()
                    page += 1
                    y = h - 20 * mm
                    c.setFont("EVSans", 10)
                c.drawString(margin, y, line)
                y -= 14
            y -= 8
        c.setFont("EVSans", 7)
        c.drawRightString(w - margin, 10 * mm, str(page))
        c.showPage()
        page += 1
    c.save()
    return buf.getvalue()
