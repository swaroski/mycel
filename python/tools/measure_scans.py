"""How often an invoice is read right from a scan.

    python tools/measure_scans.py

Draws invented invoices as page images, spoils them the way a scanner or a phone
does, and compares what `documents.invoice` reads with what was drawn.
"""

import random
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from mycel.bench import table
from mycel.skills import documents

PAGES = 40
# name: dots per inch, degrees of tilt, blur radius, share of pixels spoiled
KINDS = {"clean, 200 dpi": (200, 0, 0, 0), "tilted, 200 dpi": (200, 0.7, 0.6, 0.002), "poor, 120 dpi": (120, 1.0, 0.8, 0.005)}


def page(r: random.Random, path: Path, dpi: int, tilt: float, blur: float, dirt: float) -> dict:
    k = dpi / 100
    number, rows = f"INV-{r.randint(1000, 99999):05}", []
    for item in r.sample(["steel bracket", "pallet move", "office chairs", "lab gloves", "cable drum"], r.randint(1, 4)):
        quantity, price = r.randint(1, 60), r.randint(150, 90000)
        rows.append((item, str(quantity), f"{price / 100:,.2f}", f"{quantity * price / 100:,.2f}"))
    total = f"{sum(float(a.replace(',', '')) for *_, a in rows):,.2f}"
    sheet = Image.new("L", (int(827 * k), int(620 * k)), 255)
    ink, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=int(15 * k))
    write = lambda x, y, words: ink.text((x * k, y * k), words, fill=20, font=font)  # noqa: E731
    write(60, 50, "Castor & Vale LLP")
    write(60, 90, f"Invoice Number: {number}")
    write(60, 120, "Date: 2025-03-14")
    for n, row in enumerate(rows):
        for x, words in zip((60, 380, 500, 640), row):
            write(x, 180 + n * 30, words)
    write(60, 340, f"Total due: {total}")
    sheet = sheet.rotate(r.uniform(-tilt, tilt), fillcolor=255, resample=Image.Resampling.BICUBIC)
    if blur:
        sheet = sheet.filter(ImageFilter.GaussianBlur(blur * k / 2))
    dots = sheet.load()
    for _ in range(int(dirt * sheet.width * sheet.height)):
        dots[r.randrange(sheet.width), r.randrange(sheet.height)] = r.choice([0, 90, 255])
    sheet.save(path)
    return {"invoice_id": number, "total": total, "rows": rows}


def one(job: tuple[str, int]) -> tuple[str, bool, bool, int, int]:
    kind, seed = job
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "page.png"
        drawn = page(random.Random(seed), path, *KINDS[kind])
        read = documents.invoice(path)
    right = lambda name: name in read.fields and read.fields[name].value == drawn[name]  # noqa: E731
    rows = {(i, str(q), f"{p:,.2f}", f"{a:,.2f}") for i, q, p, a, _ in read.lines}
    return kind, right("invoice_id"), right("total"), len(rows & set(drawn["rows"])), len(drawn["rows"])


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(one, [(k, s) for k in KINDS for s in range(PAGES)]))
    out = []
    for kind in KINDS:
        mine = [g for g in got if g[0] == kind]
        out.append({"scan": kind, "pages": PAGES, "number right": sum(g[1] for g in mine), "total right": sum(g[2] for g in mine), "item rows right": f"{sum(g[3] for g in mine)} of {sum(g[4] for g in mine)}"})
    print(table(out))
