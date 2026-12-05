"""Build docs/demo.gif from the example's own files: the sheet, what the rules marked on it, and the part list.

    python examples/make_example.py
    python examples/make_demo_gif.py
"""
from __future__ import annotations

import csv
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs" / "demo.gif"
W, PAD = 1000, 24
CROP = (60, 30, 1700, 790)            # the part of the 1834 px wide rendering that holds the views and labels
BG, INK, MUTED, LINE = (13, 17, 23), (230, 237, 243), (139, 148, 158), (48, 54, 61)
ACCENT, OK, WARN = (240, 136, 62), (63, 185, 80), (210, 153, 34)


def font(size: int, bold: bool = False):
    for name in (("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def sheet_picture(overlay: bool) -> Image.Image:
    if overlay:
        im = Image.open(HERE / "overlay.png").convert("RGB")
    else:
        page = fitz.open(HERE / "synthetic_frame.pdf")[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(1834 / page.rect.width, 1834 / page.rect.width))
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    im = im.crop(CROP)
    width = W - 2 * PAD
    return im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)


def rows() -> list[dict]:
    with open(HERE / "part_list.csv", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


COLS = [("Pos", 44), ("Part name", 250), ("Type", 92), ("Length mm", 90), ("Working", 92), ("Qty", 46), ("Basis / review note", 338)]


def frame(step: int, caption: str, picture: Image.Image, shown: int, data: list[dict]) -> Image.Image:
    row_h, head_h, top = 30, 34, 64
    table_y = top + picture.height + 22
    height = table_y + head_h + row_h * len(data) + PAD
    im = Image.new("RGB", (W, height), BG)
    d = ImageDraw.Draw(im)
    d.ellipse((PAD, 18, PAD + 30, 48), fill=ACCENT)
    d.text((PAD + 15, 33), str(step), font=font(17, True), fill=BG, anchor="mm")
    d.text((PAD + 44, 33), caption, font=font(20, True), fill=INK, anchor="lm")
    im.paste(picture, (PAD, top))
    d.rectangle((PAD - 1, top - 1, W - PAD, top + picture.height), outline=LINE)
    x = PAD
    d.rectangle((PAD, table_y, W - PAD, table_y + head_h), fill=(28, 35, 48))
    for name, width in COLS:
        d.text((x + 8, table_y + head_h / 2), name, font=font(14, True), fill=MUTED, anchor="lm")
        x += width
    for i, row in enumerate(data):
        y = table_y + head_h + i * row_h
        d.line((PAD, y, W - PAD, y), fill=LINE)
        if i >= shown:
            continue
        review = row["Review note"]
        basis = row["Length basis"] if row["Length mm"] else row["Qty basis"]
        note = f"{basis}; {review}" if review else basis
        cells = [row["Pos"], row["Part name"], row["Type"], row["Length mm"], row["Working"], row["Qty"], note]
        x = PAD
        for (name, width), value in zip(COLS, cells):
            colour = INK
            if name.startswith("Basis"):
                colour = WARN if review else OK
            text = value if len(value) < 46 else value[:44] + "…"
            d.text((x + 8, y + row_h / 2), text, font=font(14), fill=colour, anchor="lm")
            x += width
    d.rectangle((PAD, table_y, W - PAD, table_y + head_h + row_h * len(data)), outline=LINE)
    return im


def main() -> None:
    data = rows()
    plain, marked = sheet_picture(False), sheet_picture(True)
    frames = [(frame(1, "A drawing with no bill of materials", plain, 0, data), 1800),
              (frame(2, "The rules find views, dimensions, labels and profile members", marked, 0, data), 2200)]
    for n in range(1, len(data) + 1):
        frames.append((frame(3, "Each row of the part list says where its value comes from", marked, n, data), 650))
    frames[-1] = (frames[-1][0], 3200)
    palette = frames[-1][0].quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    images = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f, _ in frames]
    OUT.parent.mkdir(exist_ok=True)
    images[0].save(OUT, save_all=True, append_images=images[1:], duration=[ms for _, ms in frames], loop=0, optimize=True)
    frames[-1][0].save(OUT.with_name("demo_result.png"), optimize=True)
    print(OUT, OUT.stat().st_size // 1024, "KB", images[0].size, len(images), "frames")


if __name__ == "__main__":
    main()
