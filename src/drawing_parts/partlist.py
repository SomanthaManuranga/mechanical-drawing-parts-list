"""Build the candidate part list from per-view evidence, without inventing values."""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .bom import LENGTH_WORD, name_size
from .members import SIZE_RE, group_lengths
from .models import Annotation, FieldValue, Member, PartCandidate


def _tokens(text: str, cfg: dict) -> set[str]:
    # Only real words: sizes and colours are shared by parts that have nothing else in common.
    a_cfg = cfg["annotations"]
    words = re.findall(r"[^\W\d_]+", text.lower())
    return {w for w in words if len(w) >= a_cfg["match_min_token_length"] and w not in a_cfg["match_stopwords"]}


def match_score(label: str, item: str, cfg: dict) -> int:
    """How many words of a leader label name the same thing as a part, for example Griff and Türgriffe."""
    label_type, item_type = classify_type(label, cfg), classify_type(item, cfg)
    if label_type and item_type and label_type != item_type:
        return 0
    # Printed sizes that differ mean different parts: Profil 80x40 is not Profil 40x40.
    label_sizes = {(a, b) for a, b in SIZE_RE.findall(label)}
    item_sizes = {(a, b) for a, b in SIZE_RE.findall(item)}
    if label_sizes and item_sizes and not label_sizes & item_sizes:
        return 0
    other = _tokens(item, cfg)
    return sum(1 for a in _tokens(label, cfg) if any(a == b or a in b or b in a for b in other))


def labels_match(label: str, item: str, cfg: dict) -> bool:
    return match_score(label, item, cfg) > 0


def classify_type(text: str, cfg: dict) -> str | None:
    """Type from the first word ending in a known term, since a compound ends in its head noun.

    So Winkelstellfuß is a foot, while Profilenden (profile ends) and eingeschlossenen are neither.
    """
    lowered = text.lower()
    terms = [(k, t) for t, keywords in cfg["parts"]["type_keywords"].items() for k in keywords]
    for keyword, part_type in terms:
        if " " in keyword and keyword in lowered:
            return part_type
    endings = cfg["parts"]["word_endings"]
    system = cfg["parts"].get("system_types", [])
    breaks = cfg["parts"].get("name_break_words", [])
    first, after = None, 0
    for word in re.findall(r"[^\W_]+|[,;(]", lowered):
        if first:
            # The accessory is named right after the system and its line number, before any size: at most three
            # words on. "Profil 8 40x40 mit Abdeckkappen" and "Profile 40x40 ... verschlossen" are the profile.
            if word in ",;(" or word in breaks or re.match(r"\d+(?:[.,]\d+)?x\d", word):
                return first
            if not word.isdigit():
                after += 1
                if after > 3:
                    return first
        best = None
        for keyword, part_type in terms:
            if " " in keyword:
                continue
            if len(keyword) >= 5:
                matched = any(word.endswith(keyword + ending) for ending in endings)
            else:
                matched = word == keyword
            if matched and (best is None or len(keyword) > best[0]):
                best = (len(keyword), part_type, any(word == keyword + ending for ending in endings))
        if not best:
            continue
        if first:
            if best[1] != first:
                return best[1]
            continue
        # A catalogue names an accessory by its profile system first: "Profil 8 Abdeckkappe 40x40" is a cap for
        # profile line 8, "Profil 8 Nutenstein M6" a slot nut. So the bare word "Profil" decides only if no other
        # part word follows it in the same phrase. A compound (Strebenprofil, Abdeckprofil) is its own name.
        if best[1] in system and best[2]:
            first = best[1]
            continue
        return best[1]
    return first


def is_not_a_part(annotation: Annotation, cfg: dict) -> bool:
    """Headings, negated wording ("keine Scheibe") and features ("Durchbruch") are not parts to order."""
    a_cfg = cfg["annotations"]
    if annotation.text.rstrip().endswith(":"):
        return True
    lowered = f"{annotation.name.lower().strip()} "
    if any(lowered.startswith(p) for p in a_cfg["negative_prefixes"]):
        return True
    if any(symbol in annotation.text for symbol in a_cfg["feature_symbols"]):
        return True
    # The first word decides: "Gewinde M5" is a feature, while "Gewindehülse" and "Kappe mit Loch" are parts.
    words = re.findall(r"[^\W\d_]+", lowered)
    return bool(words) and any(words[0].endswith(term) for term in a_cfg["feature_terms"])


def _code(text: str | None) -> str:
    """A part number as compared: letters and digits only, so "0.0.265.31" and "0_0_265_31" are the same number."""
    return re.sub(r"[\W_]+", "", str(text or "").lower())


def _key(annotation: Annotation) -> str:
    if annotation.kind == "table_row":
        return f"table row {annotation.id}"  # each row is its own part, even when two rows share a name
    return annotation.article or re.sub(r"\W+", " ", annotation.name.lower()).strip()


def build_parts(annotations: list[Annotation], members: list[Member], cfg: dict) -> tuple[list[PartCandidate], list[Annotation]]:
    """Group evidence into parts. The same part labelled in several views stays one part; counts are never added."""
    groups: dict[str, list[Annotation]] = defaultdict(list)
    review: list[Annotation] = []
    rest: list[Annotation] = []
    sentence = cfg["annotations"]["sentence_min_words"]
    row_codes = {c for a in annotations if a.kind == "table_row" for c in map(_code, [a.article, *a.codes]) if len(c) >= 5}
    for a in annotations:
        printed_part = a.article or a.quantity is not None
        if a.kind != "table_row" and a.article and _code(a.article) in row_codes:
            # A label on a view that carries a parts-table row's own number names that row's part again. The
            # table is the list, so the label adds no row, and it can't change the row's count either.
            review.append(a)
        elif not a.name and a.article and a.tips:
            # A leader pointing at a bare number: the part is known only by that number, which is still worth listing.
            a.name = a.article
            groups[_key(a)].append(a)
        elif not a.name or (is_not_a_part(a, cfg) and not a.article):
            review.append(a)  # nothing is left to name, or the wording is not about a part ("4x Bohrung" is holes)
        elif a.name[:1].islower() and not classify_type(a.name, cfg):
            review.append(a)  # the tail of a sentence ("pro Seite", "befestigt mit"), not a name
        elif len(a.name.split()) >= sentence and not printed_part and not a.main_dimension \
                and classify_type(a.name, cfg) not in cfg["parts"]["material_types"]:
            review.append(a)  # a sentence about the drawing; one stating a size or a material can still name a part
        elif a.kind in ("list_item", "table_row") or printed_part:
            groups[_key(a)].append(a)
        else:
            rest.append(a)

    for label in rest:
        scored = sorted(((match_score(label.name, group[0].name, cfg), key) for key, group in groups.items()), reverse=True)
        best = scored[0][0] if scored else 0
        target = scored[0][1] if best and (len(scored) < 2 or scored[1][0] < best) else None
        if label.kind == "leader_label":
            if target:
                groups[target].append(label)
            elif classify_type(label.name, cfg):
                groups[_key(label)].append(label)
            else:
                review.append(label)
        elif not best and classify_type(label.name, cfg) and (
                label.main_dimension or classify_type(label.name, cfg) in cfg["parts"]["material_types"]):
            groups[_key(label)].append(label)  # a note naming a sized part or a material, such as "Boschprofil 45 x 45"
        else:
            review.append(label)

    parts = [_make_part(f"P{i + 1}", group, cfg) for i, group in enumerate(groups.values())]
    parts = _merge_translations(parts, cfg)
    _attach_lengths(parts, members, cfg)
    return parts, review


def _merge_translations(parts: list[PartCandidate], cfg: dict) -> list[PartCandidate]:
    """Pair parts naming the same thing in two languages: same type, size and quantity, no part number."""
    candidates: dict[tuple, list[PartCandidate]] = defaultdict(list)
    for part in parts:
        if part.article.value is None and part.part_type.value != "unknown" and part.quantity.provenance == "printed":
            candidates[(part.part_type.value, part.main_dimension.value, part.quantity.value)].append(part)
    pairs = [group for group in candidates.values() if len(group) == 2 and group[0].name.value != group[1].name.value]
    if len(pairs) < cfg["parts"]["translation_min_pairs"]:
        return parts
    dropped = set()
    for first, second in pairs:
        first.name = FieldValue(f"{first.name.value} / {second.name.value}", "printed", "high",
                                first.name.evidence + second.name.evidence, "same part named in two languages")
        first.views = sorted({*first.views, *second.views})
        dropped.add(id(second))
    return [p for p in parts if id(p) not in dropped]


def _tip_floor(group: list[Annotation]) -> tuple[int | None, str]:
    """Several leaders from one label, ending in one view, show at least that many separate pieces."""
    best, where = 0, ""
    for annotation in group:
        by_view = Counter(tip["view_id"] for tip in annotation.tips if tip["view_id"])
        for view, count in by_view.items():
            if count > best:
                best, where = count, view
    return (best, f"{best} leaders from one label reach {where}") if best >= 2 else (None, "")


def _make_part(part_id: str, group: list[Annotation], cfg: dict) -> PartCandidate:
    p_cfg = cfg["parts"]
    # The most complete wording wins: a printed code or quantity, then a list item, then a label.
    primary = min(group, key=lambda a: (a.article is None and a.quantity is None, a.kind != "list_item", -len(a.name)))
    evidence = [a.id for a in group]
    views = sorted({v for a in group for v in a.view_ids})
    reasons = []

    part_type = classify_type(primary.name, cfg)
    type_field = FieldValue(part_type or "unknown", "rule" if part_type else "unknown", "medium" if part_type else "none",
                            evidence, "keyword match on printed name" if part_type else "no keyword matched")
    if not part_type:
        reasons.append("part type not recognised")

    articles = sorted({a.article for a in group if a.article})
    if len(articles) == 1:
        article = FieldValue(articles[0], "printed", "medium", evidence, "code-like text printed with the part")
    else:
        article = FieldValue(None, "unknown", "none", [], "no article number printed" if not articles
                             else f"conflicting codes: {', '.join(articles)}")
        if articles:
            reasons.append("conflicting article numbers")

    floor, floor_basis = _tip_floor(group)
    quantities = sorted({a.quantity for a in group if a.quantity is not None})
    if len(quantities) == 1:
        sources = [a for a in group if a.quantity is not None]
        basis = f"printed in '{sources[0].text}'"
        if floor is not None:
            basis += f"; {floor_basis}"
        quantity = FieldValue(quantities[0], "printed", "high", [a.id for a in sources], basis)
        if floor is not None and floor > quantities[0]:
            reasons.append(f"printed quantity {quantities[0]} is below the {floor} leaders drawn")
    else:
        basis = "no printed quantity" if not quantities else f"different printed quantities: {quantities}; they may be separate locations"
        quantity = FieldValue(p_cfg["unknown_quantity"], "unknown", "none", [], basis)
        reasons.append("quantity not printed" if not quantities else f"different printed quantities {quantities}")

    in_name = name_size(primary.name) if part_type in p_cfg["length_required_types"] else None
    if in_name is None and primary.kind == "table_row":
        # A parts table that states a row's cut length (its length column, or "L=0250") means it, whatever the part
        # is called: a slide strip the vocabulary doesn't know is still cut to the length its row prints.
        stated = LENGTH_WORD.search(primary.name)
        in_name = ((), float(stated.group(1).replace(",", "."))) if stated else None
    if in_name:
        length = FieldValue(in_name[1], "printed", "high", evidence, "printed in the part's name")
    elif part_type in p_cfg["length_required_types"]:
        length = FieldValue(p_cfg["unknown_length"], "unknown", "none", [], "no dimension or measurement is linked to this part")
        reasons.append("length or size not linked")
    else:
        length = FieldValue(None, "unknown", "none", [],
                            "not required for this part type" if part_type else "part type unknown")

    mains = [a for a in group if a.main_dimension]
    main = (FieldValue(mains[0].main_dimension, "printed", "high", [mains[0].id], "printed in the part text")
            if mains else FieldValue(None, "unknown", "none", [], "not printed in the part text"))

    if primary.kind == "table_row":
        pass  # a row of the sheet's own parts table names a part to order
    elif primary.kind == "leader_label" and primary.article is None and primary.quantity is None:
        reasons.append("named only by a leader label; confirm it is a separate part")
    elif primary.kind == "note":
        reasons.append("printed in a note with no leader, so it is not tied to a place on the drawing")

    return PartCandidate(
        id=part_id,
        name=FieldValue(primary.name, "printed", "high", evidence),
        part_type=type_field, article=article, quantity=quantity, length=length, main_dimension=main,
        views=views, status="needs_review" if reasons else "accepted", review_reasons=reasons,
        quantity_min=floor, quantity_min_basis=floor_basis,
    )


def _sizes(part: PartCandidate) -> list[tuple[float, float]]:
    return [(float(a.replace(",", ".")), float(b.replace(",", "."))) for a, b in SIZE_RE.findall(str(part.name.value))]


def _attach_lengths(parts: list[PartCandidate], members: list[Member], cfg: dict) -> None:
    """Give each measured length to the printed profile of that width; otherwise it stays unnamed."""
    named = [p for p in parts if p.part_type.value in cfg["parts"]["length_required_types"] and p.length.provenance == "printed"]
    profiles = [p for p in parts if p.part_type.value == "profile" and p not in named]
    unnamed: dict[float, PartCandidate] = {}
    for line in group_lengths(members, cfg):
        width = line["width_mm"]
        if named:
            # The sheet prints the cut lengths in part names, as a parts table does. A length found in the views
            # confirms the part it matches, and one that matches none goes to review rather than into the list.
            fits = [p for p in named if abs(float(p.length.value) - line["length_mm"]) <= cfg["parts"]["name_length_match_mm"]
                    and (not _sizes(p) or any(width in (a, b) for a, b in _sizes(p)))]
            if fits:
                for part in fits:
                    part.views = sorted({*part.views, *line["count_by_view"]})
                    part.length.evidence = [*part.length.evidence, *line["member_ids"]]
                continue
            line["support"] = "not_in_table"
            line["note"] = "no part name on the sheet gives this length"
            owner = unnamed.get(width) or _unnamed_profile(len(parts) + 1, width, cfg)
            if width not in unnamed:
                unnamed[width] = owner
                parts.append(owner)
            owner.length_lines.append(line)
            continue
        exact = [p for p in profiles if any(a == b == width for a, b in _sizes(p))]
        loose = [p for p in profiles if any(width in (a, b) for a, b in _sizes(p))]
        unsized = [p for p in profiles if not _sizes(p)]
        candidates = exact or loose or unsized
        if candidates:
            owner = candidates[0]
            others = [str(p.name.value) for p in {id(p): p for p in [*candidates, *loose]}.values() if p is not owner]
            if others:
                line["note"] = f"width fits, but could also be: {', '.join(others)}"
        else:
            owner = unnamed.get(width)
            if owner is None:
                owner = _unnamed_profile(len(parts) + 1, width, cfg)
                unnamed[width] = owner
                parts.append(owner)
        owner.length_lines.append(line)

    for part in parts:
        if not part.length_lines:
            continue
        part.views = sorted({*part.views, *(v for line in part.length_lines for v in line["count_by_view"])})
        part.review_reasons = [r for r in part.review_reasons if r != "length or size not linked"]
        part.review_reasons.append("lengths measured from the views; confirm which pieces are ordered")
        part.status = "needs_review"
        part.length = FieldValue(None, "calculated", "medium", [m for line in part.length_lines for m in line["member_ids"]],
                                 "see length_lines")


def _unnamed_profile(number: int, width: float, cfg: dict) -> PartCandidate:
    none = FieldValue(None, "unknown", "none", [], "")
    return PartCandidate(
        id=f"P{number}",
        name=FieldValue(f"{cfg['parts']['unnamed_profile']} (width {width:g} mm)", "unknown", "none", [],
                        "lines show a profile of this width, but no name is printed for it"),
        part_type=FieldValue("profile", "rule", "low", [], "two long parallel lines one profile width apart"),
        article=none, quantity=FieldValue(cfg["parts"]["unknown_quantity"], "unknown", "none", [], "no printed quantity"),
        length=none, main_dimension=FieldValue(f"width {width:g}", "calculated", "low", [], "measured spacing"),
        views=[], status="needs_review", review_reasons=["profile name not printed", "quantity not printed"],
    )
