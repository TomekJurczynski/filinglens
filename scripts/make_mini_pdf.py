"""Generate tests/fixtures/mini_report.pdf: three pages, the last one with a ruled table.

Usage: python scripts/make_mini_pdf.py   (standard library only; the output is committed)
"""

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "mini_report.pdf"


def text(x: int, y: int, value: str, size: int = 12) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({value}) Tj ET\n"


def line(x1: int, y1: int, x2: int, y2: int) -> str:
    return f"{x1} {y1} m {x2} {y2} l S\n"


PAGE_1 = text(72, 720, "Mini Report", 20) + text(72, 690, "Annual report of Mini Corp.")
PAGE_2 = (
    text(72, 720, "Risk factors", 16)
    + text(72, 696, "Suppliers may fail to deliver on time.")
    + text(72, 680, "Cyber attacks could disrupt operations.")
)
TABLE_X = (72, 272, 372, 472)
TABLE_Y = (680, 650, 620)
ROWS = [("Revenue", "2025", "2024"), ("Net sales", "1,200", "1,100")]
PAGE_3 = text(72, 720, "Financial summary", 16)
for y in TABLE_Y:
    PAGE_3 += line(TABLE_X[0], y, TABLE_X[-1], y)
for x in TABLE_X:
    PAGE_3 += line(x, TABLE_Y[0], x, TABLE_Y[-1])
for row, y in zip(ROWS, TABLE_Y, strict=False):
    for cell, x in zip(row, TABLE_X, strict=False):
        PAGE_3 += text(x + 6, y - 20, cell)
PAGE_3 += text(72, 590, "Figures are in millions of dollars.")

streams = [PAGE_1, PAGE_2, PAGE_3]
objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(streams)))
objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(streams)} >>".encode())
for i, stream in enumerate(streams):
    page_id, content_id = 3 + 2 * i, 4 + 2 * i
    objects.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
        f"/Resources << /Font << /F1 {3 + 2 * len(streams)} 0 R >> >> >>".encode()
    )
    body = stream.encode("latin-1")
    objects.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream")
objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

pdf = bytearray(b"%PDF-1.4\n")
offsets = []
for number, body in enumerate(objects, start=1):
    offsets.append(len(pdf))
    pdf += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
xref = len(pdf)
pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
for offset in offsets:
    pdf += f"{offset:010d} 00000 n \n".encode()
pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
OUT.write_bytes(bytes(pdf))
print(f"wrote {OUT} ({len(pdf)} bytes)")
