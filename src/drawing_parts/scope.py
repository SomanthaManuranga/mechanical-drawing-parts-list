"""Is this drawing an aluminium profile structure? Checked from the sheet alone, before anything is paid for.

The pipeline is for frames, guards and enclosures built from aluminium profiles. A welded steel frame, a single pane
or a machined part isn't, and reading one would cost money for a list nobody needs. A profile drawing usually names its
profiles, slot nuts or caps. One that names nothing still counts if it draws enough profile members and nothing on it
points to welded or machined steel.
"""
from __future__ import annotations


def profile_drawing(session, cfg: dict) -> tuple[bool, str]:
    """(is it a profile structure, why), in words a person can check against the sheet."""
    s_cfg = cfg["scope"]
    text = " ".join(session.facts.text.split())
    named = [w for w in s_cfg["profile_words"] if w in text]
    if named:
        return True, f"it names {', '.join(named[:3])}"
    members = [m for r in session.results for m in r.members]
    if not text and not members:
        return False, "no text or drawn profiles found, so it may be a scan"
    steel = [w for w in s_cfg["other_material_words"] if w in text]
    if steel:
        return False, f"it names no aluminium profile, and mentions {', '.join(steel[:3])}"
    weak = [w for w in s_cfg.get("weak_other_words", []) if w in text]  # title-block fields: not proof on their own
    if weak and len(members) < s_cfg["min_members"]:
        return False, f"it names no aluminium profile, mentions {', '.join(weak[:3])}, and draws only {len(members)} profile-like members"
    if len(members) >= s_cfg["min_members"]:
        return True, f"it names no profile, but draws {len(members)} profile members"
    return False, f"it names no aluminium profile, and draws only {len(members)} profile-like members"
