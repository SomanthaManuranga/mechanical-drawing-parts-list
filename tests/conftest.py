from pathlib import Path

import fitz
import pytest

from drawing_parts.config import load_config

DRAWINGS = Path(__file__).resolve().parents[1] / "data" / "drawings"
PT_TO_MM = 25.4 / 72


@pytest.fixture(scope="session")
def cfg():
    config = load_config()
    config["reasoning"]["saved_readings"] = None  # tests read every drawing themselves and leave nothing behind
    return config


class SheetBuilder:
    """Generates drawings with a chosen layout, so rules are tested beyond the two customer sheets.

    Everything is authored in display coordinates, then written through the page's derotation.
    """

    def __init__(self, width=1200, height=800, rotation=0, text=13.6, thin=0.48, thick=0.96):
        self.doc = fitz.open()
        # A rotated page is stored with swapped sides, as CAD exports store landscape sheets.
        if rotation in (90, 270):
            self.page = self.doc.new_page(width=height, height=width)
        else:
            self.page = self.doc.new_page(width=width, height=height)
        self.page.set_rotation(rotation)
        self.to_page = self.page.derotation_matrix
        self.rotation = rotation
        self.text_size, self.thin, self.thick = text, thin, thick
        self.width, self.height = width, height

    def line(self, a, b, width=None):
        shape = self.page.new_shape()
        shape.draw_line(fitz.Point(a) * self.to_page, fitz.Point(b) * self.to_page)
        shape.finish(color=(0, 0, 0), width=self.thin if width is None else width)
        shape.commit()

    def text(self, at, string, vertical=False, size=None):
        """`at` is the left end of the baseline as seen on screen."""
        angle = 90 if vertical else 0
        self.page.insert_text(fitz.Point(at) * self.to_page, string, fontsize=size or self.text_size,
                              rotate=(self.rotation + angle) % 360, fontname="helv")

    def arrow(self, tip, direction, axis):
        length, half = self.text_size * 0.62, self.text_size * 0.1
        x, y = tip
        if axis == "H":
            base = [(x - direction * length, y - half), (x - direction * length, y + half)]
        else:
            base = [(x - half, y - direction * length), (x + half, y - direction * length)]
        shape = self.page.new_shape()
        pts = [fitz.Point(p) * self.to_page for p in (tip, base[0], base[1], tip)]
        shape.draw_polyline(pts)
        shape.finish(color=(0, 0, 0), fill=(0, 0, 0), width=self.thin)
        shape.commit()

    def dot(self, center):
        shape = self.page.new_shape()
        shape.draw_circle(fitz.Point(center) * self.to_page, self.text_size * 0.1)
        shape.finish(color=None, fill=(0, 0, 0))
        shape.commit()

    def frame_view(self, x0, y0, x1, y1, inner=None):
        """A rectangular frame of profile, with cross members so the view has enough lines."""
        inner = self.text_size * 0.83 if inner is None else inner
        for offset in (0, inner):
            self.line((x0 + offset, y0 + offset), (x1 - offset, y0 + offset), self.thick)
            self.line((x0 + offset, y1 - offset), (x1 - offset, y1 - offset), self.thick)
            self.line((x0 + offset, y0 + offset), (x0 + offset, y1 - offset), self.thick)
            self.line((x1 - offset, y0 + offset), (x1 - offset, y1 - offset), self.thick)
        for i in range(1, 12):
            x = x0 + (x1 - x0) * i / 12
            self.line((x, y0 + inner), (x, y1 - inner), self.thick)

    def member(self, x0, y0, x1, y1, width):
        """One straight profile: two edges one width apart, closed at both ends."""
        if y0 == y1:
            self.line((x0, y0), (x1, y0), self.thick)
            self.line((x0, y0 + width), (x1, y0 + width), self.thick)
            self.line((x0, y0), (x0, y0 + width), self.thick)
            self.line((x1, y0), (x1, y0 + width), self.thick)
        else:
            self.line((x0, y0), (x0, y1), self.thick)
            self.line((x0 + width, y0), (x0 + width, y1), self.thick)
            self.line((x0, y0), (x0 + width, y0), self.thick)
            self.line((x0, y1), (x0 + width, y1), self.thick)

    def iso_view(self, x0, y0, size):
        for i in range(10):
            d = i * size / 10
            self.line((x0 + d, y0 + d * 0.5), (x0 + d + size, y0 + d * 0.5 - size * 0.5), self.thick)
            self.line((x0 + d, y0 - d * 0.5), (x0 + d + size, y0 - d * 0.5 + size * 0.5), self.thick)

    def h_dimension(self, x0, x1, y, value, arrows=True):
        self.line((x0, y), (x1, y))
        if arrows:
            self.arrow((x0, y), -1, "H")
            self.arrow((x1, y), 1, "H")
        self.text(((x0 + x1) / 2 - self.text_size, y - self.text_size * 0.35), value)

    def v_dimension(self, x, y0, y1, value, arrows=True):
        self.line((x, y0), (x, y1))
        if arrows:
            self.arrow((x, y0), -1, "V")
            self.arrow((x, y1), 1, "V")
        self.text((x - self.text_size * 0.35, (y0 + y1) / 2 + self.text_size), value, vertical=True)

    def callout(self, at, lines, tip):
        """Stacked label with an underline and an angled leader ending in a dot."""
        x, y = at
        step = self.text_size * 0.96
        for i, string in enumerate(lines):
            self.text((x, y + i * step), string)
        under = y + (len(lines) - 1) * step + self.text_size * 0.3
        self.line((x, under), (x + self.text_size * 9, under))
        self.line((x, under), tip)
        self.dot(tip)

    def bullets(self, at, items):
        x, y = at
        for i, item in enumerate(items):
            self.text((x, y + i * self.text_size * 1.1), "•")
            self.text((x + self.text_size * 2, y + i * self.text_size * 1.1), item)

    def titleblock(self, words, at=None):
        x, y = at or (self.width - self.text_size * 16, self.height - self.text_size * 6)
        for i, word in enumerate(words):
            self.text((x, y + i * self.text_size * 0.9), word, size=self.text_size * 0.6)

    def mm(self, value, scale):
        return value / scale / PT_TO_MM

    def filler(self, n=120):
        """Short ticks in the outer margin, so a small sheet still has enough vector lines to classify as vector."""
        for i in range(n):
            self.line((self.width * 0.1 + i * 0.5, self.height - 3), (self.width * 0.1 + i * 0.5, self.height - 1))

    def close(self):
        self.doc.close()


@pytest.fixture()
def sheet():
    builders = []

    def make(**kwargs):
        builder = SheetBuilder(**kwargs)
        builders.append(builder)
        return builder

    yield make
    for builder in builders:
        builder.close()


def standard_sheet(make, scale=10, **kwargs):
    """Two main views, one good and one wrong dimension, a callout, a list and an unrelated label."""
    s = make(**kwargs)
    u = s.text_size
    width = s.mm(1000, scale)
    s.frame_view(8 * u, 8 * u, 8 * u + width, 24 * u)
    x2 = 8 * u + width + 12 * u
    s.frame_view(x2, 8 * u, x2 + 16 * u, 24 * u)
    s.h_dimension(8 * u, 8 * u + width, 27 * u, "1000")
    s.h_dimension(x2, x2 + 16 * u, 27 * u, "9999")
    s.callout((8 * u, 34 * u), ["3x Winkelsatz 8", "0.0.111.22"], (9 * u, 23.5 * u))
    s.callout((24 * u, 34 * u), ["Griff"], (x2 + 1 * u, 23.5 * u))
    s.text((8 * u, 42 * u), "Trennstelle")
    s.bullets((30 * u, 42 * u), ["Türgriffe", "Alu-Profil 40x40"])
    s.titleblock(["Maßstab", f"1:{scale}", "Benennung", "Allgemeintoleranz"])
    s.filler()
    return s


def real_drawing(name):
    path = DRAWINGS / f"{name}.pdf"
    if not path.exists():
        pytest.skip(f"{path} is not available")
    return path
