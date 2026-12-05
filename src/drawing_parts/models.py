"""Records passed between stages. All coordinates are display points on the rotated page."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

Box = tuple[float, float, float, float]
Point = tuple[float, float]


@dataclass
class TextLine:
    id: str
    text: str
    bbox: Box
    vertical: bool
    size: float


@dataclass
class Segment:
    id: str
    x0: float
    y0: float
    x1: float
    y1: float
    width: float
    dashed: bool = False

    @property
    def length(self) -> float:
        return ((self.x1 - self.x0) ** 2 + (self.y1 - self.y0) ** 2) ** 0.5

    @property
    def bbox(self) -> Box:
        return (min(self.x0, self.x1), min(self.y0, self.y1), max(self.x0, self.x1), max(self.y0, self.y1))


@dataclass
class Arrow:
    id: str
    apex: Point
    axis: str  # "H", "V" or "OBLIQUE"
    sign: int  # direction the tip points along the axis: +1, -1, or 0 when oblique


@dataclass
class Dot:
    id: str
    center: Point
    size: float = 0.0


@dataclass
class PageEvidence:
    page: int
    width: float
    height: float
    rotation: int
    source_type: str  # "vector", "scan" or "mixed"
    texts: list[TextLine]
    segments: list[Segment]
    arrows: list[Arrow]
    dots: list[Dot]
    titleblock: Optional[Box]
    declared_scale: Optional[float]
    frame: Box
    text_unit: float  # median text height in points; tolerances are multiples of this
    annotation_max_width: Optional[float]  # None when the page has only one common line weight
    scale_notes: list[dict] = field(default_factory=list)
    annotation_line_ids: set[str] = field(default_factory=set)  # dimension, witness and leader lines
    raster_boxes: list[Box] = field(default_factory=list)  # parts of the drawing stored as images
    text_source: str = "text layer"  # or "OCR", when the page has no text layer and its text was read from the picture
    lines_from_image: bool = False  # some lines were read from a picture (a scan, or a view pasted in as an image)
    measured_scale: Optional[float] = None  # set when printed dimensions measure a clearly different scale from the title block's
    scale_note: str = ""  # what was done about it, in words, for the drawing's notes


@dataclass
class Dimension:
    id: str
    text_id: str
    raw: str
    value: float
    prefix: str
    auxiliary: bool
    axis: str
    bbox: Box
    span_pt: Optional[float] = None
    tips: Optional[list[Point]] = None
    arrow_ids: Optional[list[str]] = None
    implied_scale: Optional[float] = None
    scale_check: str = "unresolved"  # pass, fail, unverified, unresolved
    scale_basis: str = ""
    terminator: str = ""  # arrow, line
    view_id: Optional[str] = None
    view_basis: str = ""  # witness lines, nearest view


@dataclass
class View:
    id: str
    bbox: Box
    segment_count: int
    view_type: str  # orthographic, isometric, section, detail, raster (stored as an image)
    label: Optional[str] = None
    declared_scale: Optional[float] = None
    scale_basis: str = ""
    implied_scale: Optional[float] = None
    crop_path: Optional[str] = None
    dimension_ids: list[str] = field(default_factory=list)
    annotation_ids: list[str] = field(default_factory=list)


@dataclass
class Annotation:
    id: str
    kind: str  # callout, leader_label, list_item, note
    text: str
    text_ids: list[str]
    bbox: Box
    name: str = ""  # the text without its quantity and article
    quantity: Optional[int] = None
    article: Optional[str] = None
    main_dimension: Optional[str] = None
    tips: list[dict] = field(default_factory=list)  # {"point", "terminator", "view_id"}
    view_ids: list[str] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)  # a parts-table row's other numbers (order no., catalogue no.)


@dataclass
class Member:
    """A straight profile seen in one view: two long parallel lines one profile width apart."""

    id: str
    view_id: str
    angle: float  # 0 along the sheet, 90 up it
    width_mm: float
    length_mm: float
    scale: float
    scale_basis: str
    ends: list[Point]
    width_source: str  # printed, spacing
    foreshortened: bool = False  # oblique in this view, so the true length may be longer
    exact_length: Optional[float] = None  # from printed dimensions, when its ends land on them
    length_source: str = "measured"  # printed, derived or measured
    working: str = ""  # how the printed numbers give this length, such as "1596 - 40 - 40"
    dimension_ids: list[str] = field(default_factory=list)
    remainder: bool = False  # the leftover beside a longer collinear piece, not a piece of its own
    closed_ends: int = 0  # how many of its two ends lines close across the full width
    alternative: bool = False  # a longer span over split pieces, kept only if printed dimensions confirm it


@dataclass
class FieldValue:
    """provenance is one of: printed, calculated, external, rule, unknown."""

    value: object
    provenance: str
    confidence: str  # high, medium, low, none
    evidence: list[str] = field(default_factory=list)
    basis: str = ""


@dataclass
class PartCandidate:
    id: str
    name: FieldValue
    part_type: FieldValue
    article: FieldValue
    quantity: FieldValue
    length: FieldValue
    main_dimension: FieldValue
    views: list[str]
    status: str  # accepted, needs_review
    review_reasons: list[str] = field(default_factory=list)
    quantity_min: Optional[int] = None  # a floor the drawing shows, not the total
    quantity_min_basis: str = ""
    length_lines: list[dict] = field(default_factory=list)  # one per distinct measured length
