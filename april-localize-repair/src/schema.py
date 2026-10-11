"""Normalized sample schema for APRIL Phase 0 analysis.

Raw JSONL files differ slightly per error type, so every access goes through
``.get()`` and a single flat dict schema is produced.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

from align import (
    Hunk,
    diagnostic_distance,
    edit_span_union,
    extract_hunks,
    count_lines,
    hunk_edit_lines,
    replacement_line_count,
    replay_patch,
    sha256,
    collapse_to_single_hunk,
    single_span_coverable,
    enclosing_span_replays,
)

# Fields that must never appear in a model input.
LEAKY_FIELDS = (
    "correct_proof",
    "correct_name",
    "correct_formal",
    "correct_informal",
    "explanation",
    "fix_suggestion",
)

TASK_INPUT_FIELDS = (
    "incorrect_proof",
    "error",
    "state_at_error",
    "line",
    "col",
    "line_at_error",
    "source",
    "error_type",
)


@dataclass
class NormalizedSample:
    sample_id: str
    group_id: str
    split: str
    error_type: str
    source: str | None
    file: str
    # diagnostics
    error_line_1based: int | None
    error_col: int | None
    error_msg: str | None
    line_at_error: str | None
    state_at_error: str | None
    # geometry
    n_lines_incorrect: int
    n_lines_correct: int
    n_hunks: int
    hunks: list[dict[str, Any]] = field(default_factory=list)
    edit_line_count: int = 0
    replacement_line_count: int = 0
    span_start: int | None = None
    span_end: int | None = None
    single_span_coverable: bool = False
    enclosing_span_replays: bool = False
    patch_replay_exact: bool = False
    # diagnostic-vs-edit relation
    diagnostic_inside_edit: bool | None = None
    distance_to_edit_lines: int | None = None
    distance_insert_prev: int | None = None
    line_at_error_matches_source: bool | None = None
    # provenance
    src_hash: str | None = None
    theorem: str | None = None
    has_correct_name: bool = False
    reference_validated: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        return d


def iter_raw(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                yield {"__json_error__": str(exc), "__lineno__": lineno}


def _as_int(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def normalize_record(raw: dict[str, Any], file_label: str) -> NormalizedSample | None:
    """Build a NormalizedSample; returns None if the record is unusable."""
    incorrect = raw.get("incorrect_proof")
    correct = raw.get("correct_proof")
    if not isinstance(incorrect, str) or not isinstance(correct, str) or not incorrect:
        return None

    error_type = str(raw.get("error_type") or "").lower()
    split = str(raw.get("split") or "")
    src = split_lines_safe(incorrect)
    dst = split_lines_safe(correct)

    if not error_type:
        error_type = infer_error_type(file_label)
    if not split:
        split = infer_split(file_label)

    hunks = extract_hunks(incorrect, correct)
    replay_ok = replay_patch(incorrect, hunks) == correct

    line_1b = _as_int(raw.get("line"))
    dist = diagnostic_distance(line_1b, hunks)
    dist_prev = diagnostic_distance(line_1b, hunks, insert_anchor_offset=-1)

    inside: bool | None = None
    if line_1b is not None and hunks:
        inside = dist == 0

    span = edit_span_union(hunks) if hunks else None

    line_at_error = raw.get("line_at_error")
    matches: bool | None = None
    if line_1b is not None and isinstance(line_at_error, str) and 1 <= line_1b <= len(src):
        matches = src[line_1b - 1].strip() == line_at_error.strip()

    return NormalizedSample(
        sample_id=sha256(f"{incorrect}\x00{error_type}"),
        group_id=sha256(correct),
        split=split,
        error_type=error_type,
        source=raw.get("source"),
        file=file_label,
        error_line_1based=line_1b,
        error_col=_as_int(raw.get("col")),
        error_msg=raw.get("error"),
        line_at_error=line_at_error,
        state_at_error=raw.get("state_at_error"),
        n_lines_incorrect=len(src),
        n_lines_correct=len(dst),
        n_hunks=len(hunks),
        hunks=[h.to_json() for h in hunks],
        edit_line_count=hunk_edit_lines(hunks),
        replacement_line_count=replacement_line_count(hunks),
        span_start=span[0] if span else None,
        span_end=span[1] if span else None,
        single_span_coverable=single_span_coverable(incorrect, correct, hunks),
        enclosing_span_replays=enclosing_span_replays(incorrect, correct, hunks),
        patch_replay_exact=replay_ok,
        diagnostic_inside_edit=inside,
        distance_to_edit_lines=dist,
        distance_insert_prev=dist_prev,
        line_at_error_matches_source=matches,
        src_hash=raw.get("src_hash"),
        theorem=raw.get("theorem"),
        has_correct_name=raw.get("correct_name") is not None,
        reference_validated=None,
        extra={
            "has_state_at_error": isinstance(raw.get("state_at_error"), str)
            and bool(raw.get("state_at_error")),
            "has_explanation": raw.get("explanation") is not None,
            "has_fix_suggestion": raw.get("fix_suggestion") is not None,
            "null_correct_name": raw.get("correct_name") is None,
        },
    )


def split_lines_safe(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def infer_error_type(label: str) -> str:
    for t in ("thme", "tme", "lme", "mlme"):
        if t in label.lower():
            return t
    return ""


def infer_split(label: str) -> str:
    for s in ("train", "val", "test"):
        if s in label.lower():
            return s
    return ""


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
