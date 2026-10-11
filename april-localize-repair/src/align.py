"""Line-space alignment: reference edit extraction, replay, diagnostic distance.

Everything operates on raw strings with ``splitlines(keepends=True)`` so that
indentation, trailing newlines, unicode and empty lines are preserved exactly.
The reference edit is the *minimal* textual change that turns ``incorrect_proof``
into ``correct_proof`` for this specific reference pair.  It is a
reference-edit localization label, NOT a claim about the unique semantic root
cause of the Lean error.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Iterable


@dataclass
class Hunk:
    tag: str  # "replace" | "delete" | "insert"
    start: int  # 0-based, half-open [start, end)
    end: int
    replacement: list[str] = field(default_factory=list)

    @property
    def is_insert(self) -> bool:
        return self.start == self.end

    def covered_lines(self) -> list[int]:
        """0-based line positions of the *incorrect* proof touched by this hunk.

        replace/delete -> every removed line index.
        insert         -> the single insertion anchor index ``start``.
        """
        if self.is_insert:
            return [self.start]
        return list(range(self.start, self.end))

    def to_json(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "start": self.start,
            "end": self.end,
            "replacement": "".join(self.replacement),
        }


def split_lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def extract_hunks(incorrect: str, correct: str, autojunk: bool = False) -> list[Hunk]:
    """Minimal line-level opcodes between incorrect (a) and correct (b)."""
    src = split_lines(incorrect)
    dst = split_lines(correct)
    sm = SequenceMatcher(a=src, b=dst, autojunk=autojunk)
    hunks: list[Hunk] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        hunks.append(Hunk(tag=tag, start=i1, end=i2, replacement=dst[j1:j2]))
    return hunks


def replay_patch(incorrect: str, hunks: Iterable[Hunk]) -> str:
    """Apply hunks to the incorrect proof, right-to-left, and return text."""
    lines = split_lines(incorrect)
    for h in sorted(hunks, key=lambda x: x.start, reverse=True):
        lines[h.start : h.end] = list(h.replacement)
    return "".join(lines)


def count_lines(text: str) -> int:
    return len(split_lines(text))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def diagnostic_distance(
    error_line_1based: int | None,
    hunks: list[Hunk],
    *,
    insert_anchor_offset: int = 0,
) -> int | None:
    """min_p |ell - p| with ell 0-based diagnostic line.

    ``insert_anchor_offset`` shifts insert anchors: 0 -> use h.start (plan
    default), -1 -> treat the insertion as sitting between start-1 and start and
    credit the preceding line.  Reported as a sensitivity variant.
    """
    if error_line_1based is None or not hunks:
        return None
    ell = error_line_1based - 1
    positions: list[int] = []
    for h in hunks:
        if h.is_insert:
            positions.append(max(0, h.start + insert_anchor_offset))
        else:
            positions.extend(range(h.start, h.end))
    if not positions:
        return None
    return min(abs(ell - p) for p in positions)


def edit_span_union(hunks: list[Hunk]) -> tuple[int, int]:
    """Enclosing [min_start, max_end) of all hunks (edit bounding box)."""
    return min(h.start for h in hunks), max(h.end for h in hunks)


def single_span_coverable(incorrect: str, correct: str, hunks: list[Hunk]) -> bool:
    """True when the reference edit is literally ONE contiguous changed region.

    This is the criterion the §6 Edit protocol needs: ``start/end`` plus a
    ``replacement`` that is exactly the corrected lines for that region.  With
    two separated hunks the enclosing span would have to *re-emit unchanged
    interior lines*, which is no longer a local edit (and lets the model
    rewrite text it never needed to touch), so that case is excluded.

    See :func:`enclosing_span_replays` for the weaker, degenerate property
    (any multi-hunk edit has an enclosing box that can trivially re-emit the
    middle), which is reported separately for transparency.
    """
    return len(hunks) <= 1


def enclosing_span_replays(incorrect: str, correct: str, hunks: list[Hunk]) -> bool:
    """Weaker property: one enclosing box that replays to ``correct``.

    True for essentially every multi-hunk edit, because the generated
    replacement simply contains the unchanged interior lines verbatim.  Kept
    only so the report can quantify how much of a 'single-span' claim would be
    vacuous.
    """
    if len(hunks) <= 1:
        return True
    one = collapse_to_single_hunk(incorrect, correct, hunks)
    if one is None:
        return False
    return replay_patch(incorrect, [one]) == correct


def hunk_edit_lines(hunks: list[Hunk]) -> int:
    """Number of incorrect-proof lines removed/covered by the edit."""
    return sum(max(1, h.end - h.start) for h in hunks)


def replacement_line_count(hunks: list[Hunk]) -> int:
    return sum(len(h.replacement) for h in hunks)


def collapse_to_single_hunk(incorrect: str, correct: str, hunks: list[Hunk]) -> Hunk | None:
    """Build the single enclosing hunk and verify it replays to ``correct``."""
    if not hunks:
        return None
    s, e = edit_span_union(hunks)
    # Reconstruct replacement by replaying only hunks inside the window on the
    # incorrect window and diffing against the correct window of same extent.
    src = split_lines(incorrect)
    dst = split_lines(correct)
    d_start = s  # aligned because everything before s is equal
    d_end = len(dst) - (len(src) - e)
    if d_end < d_start:
        return None
    h = Hunk(tag="replace", start=s, end=e, replacement=dst[d_start:d_end])
    return h
