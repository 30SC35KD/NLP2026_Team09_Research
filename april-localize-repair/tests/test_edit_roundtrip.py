"""Unit tests for reference-edit extraction, replay and diagnostic distance.

Run with:  python -m pytest tests/ -q      (or)  python tests/test_edit_roundtrip.py
Requires no third-party packages.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from align import (  # noqa: E402
    Hunk,
    collapse_to_single_hunk,
    count_lines,
    diagnostic_distance,
    edit_span_union,
    enclosing_span_replays,
    extract_hunks,
    replay_patch,
    single_span_coverable,
)

BAD = """import Mathlib
open Real

theorem t (x : ℝ) : x = x := by
  rw [Eq.symm]
  apply le_refl
"""


def roundtrip(bad: str, good: str) -> None:
    hunks = extract_hunks(bad, good)
    assert replay_patch(bad, hunks) == good, (
        f"replay mismatch\n--- expected ---\n{good!r}\n--- got ---\n"
        f"{replay_patch(bad, hunks)!r}"
    )


class TestRoundtrip(unittest.TestCase):
    def test_identical(self):
        roundtrip(BAD, BAD)
        self.assertEqual(extract_hunks(BAD, BAD), [])

    def test_single_line_replace(self):
        good = BAD.replace("  rw [Eq.symm]", "  rw [eq_comm]")
        roundtrip(BAD, good)
        h = extract_hunks(BAD, good)
        self.assertEqual(len(h), 1)
        self.assertEqual((h[0].tag, h[0].start, h[0].end), ("replace", 4, 5))

    def test_replace_first_and_last_line(self):
        good = "import Mathlib\nopen Real\n\ntheorem t (x : ℝ) : x = x := by\n  exact rfl\n-- trailing\n"
        roundtrip(BAD, good)
        hunks = extract_hunks(BAD, good)
        self.assertTrue(hunks)

    def test_insert_line(self):
        good = BAD.replace("  rw [Eq.symm]", "  rw [Eq.symm]\n  simp")
        roundtrip(BAD, good)

    def test_delete_line(self):
        good = BAD.replace("  rw [Eq.symm]\n", "")
        roundtrip(BAD, good)

    def test_multiple_disjoint_hunks(self):
        bad = "import Mathlib\nopen Real\n\ntheorem t (x : ℝ) : x = x := by\n  rw [Eq.symm]\n  apply le_refl\n"
        good = "import Mathlib.Tactic\nopen Real\n\ntheorem t (x : ℝ) : x = x := by\n  rw [Eq.symm]\n  exact rfl\n"
        roundtrip(bad, good)
        hunks = extract_hunks(bad, good)
        self.assertGreater(len(hunks), 1)
        # two separated edits can NOT be expressed as one contiguous span,
        # because the unchanged lines between them would have to be re-emitted
        self.assertFalse(single_span_coverable(bad, good, hunks))

    def test_unicode_and_indentation_preserved(self):
        bad = "theorem u : (λ x, x) = id := by\n  simp\n  -- ⊤ ≤ ⊤\n"
        good = "theorem u : (λ x, x) = id := by\n  simp\n  rfl\n  -- ⊤ ≤ ⊤\n"
        roundtrip(bad, good)

    def test_no_trailing_newline(self):
        bad = "a\nb"
        good = "a\nc"
        roundtrip(bad, good)
        self.assertEqual(replay_patch(bad, extract_hunks(bad, good)), good)

    def test_blank_line_edit(self):
        bad = "a\n\nb\n"
        good = "a\nb\n"
        roundtrip(bad, good)

    def test_reverse_order_replay(self):
        bad = "1\n2\n3\n4\n5\n"
        good = "X\n2\n3\nY\n5\n"
        roundtrip(bad, good)

    def test_hunks_do_not_mutate_input(self):
        bad = "a\nb\nc\n"
        good = "a\nX\nc\n"
        hunks = extract_hunks(bad, good)
        replay_patch(bad, hunks)
        self.assertEqual(bad, "a\nb\nc\n")


class TestDistance(unittest.TestCase):
    def test_zero_on_edit_line(self):
        hunks = [Hunk("replace", 4, 5, ["  rw [eq_comm]\n"])]
        self.assertEqual(diagnostic_distance(5, hunks), 0)

    def test_one_line_above(self):
        hunks = [Hunk("replace", 4, 5, [])]
        self.assertEqual(diagnostic_distance(4, hunks), 1)

    def test_insert_anchor(self):
        hunks = [Hunk("insert", 3, 3, ["  simp\n"])]
        # default convention: the insertion is anchored at index 3 itself
        self.assertEqual(diagnostic_distance(4, hunks), 0)
        # sensitivity convention: the insertion belongs after the previous line
        self.assertEqual(
            diagnostic_distance(4, hunks, insert_anchor_offset=-1), 1
        )

    def test_none_line_or_no_hunks(self):
        self.assertIsNone(diagnostic_distance(None, [Hunk("replace", 1, 2, [])]))
        self.assertIsNone(diagnostic_distance(3, []))

    def test_multiline_hunk_covers_all_lines(self):
        hunks = [Hunk("replace", 2, 5, [])]
        for line in (3, 4, 5):
            self.assertEqual(diagnostic_distance(line, hunks), 0)


class TestSpan(unittest.TestCase):
    def test_single_span_coverable_single_hunk(self):
        bad, good = "a\nb\nc\n", "a\nX\nc\n"
        self.assertTrue(single_span_coverable(bad, good, extract_hunks(bad, good)))

    def test_single_span_not_coverable_for_separated_hunks(self):
        bad = "a\nb\nc\nd\ne\n"
        good = "a\nX\nc\nd\nY\n"
        hunks = extract_hunks(bad, good)
        self.assertGreater(len(hunks), 1)
        self.assertFalse(single_span_coverable(bad, good, hunks))

    def test_enclosing_span_replays_is_weak(self):
        # the weak property holds for separated hunks only by re-emitting the
        # unchanged interior lines verbatim -- that is why it is not the
        # adoption criterion
        bad = "a\nb\nc\nd\ne\n"
        good = "a\nX\nc\nd\nY\n"
        hunks = extract_hunks(bad, good)
        self.assertTrue(enclosing_span_replays(bad, good, hunks))
        self.assertFalse(single_span_coverable(bad, good, hunks))

    def test_span_union(self):
        self.assertEqual(
            edit_span_union([Hunk("replace", 2, 4, []), Hunk("insert", 9, 9, [])]),
            (2, 9),
        )

    def test_collapse_roundtrip_when_gap_unchanged(self):
        bad = "a\nb\nc\nd\ne\nf\n"
        good = "a\nB\nc\nd\nE\nf\n"
        hunks = extract_hunks(bad, good)
        one = collapse_to_single_hunk(bad, good, hunks)
        self.assertIsNotNone(one)
        self.assertEqual(replay_patch(bad, [one]), good)

    def test_length_helper(self):
        self.assertEqual(count_lines("a\nb\n"), 2)
        self.assertEqual(count_lines("a"), 1)


class TestDatasetRoundtrip(unittest.TestCase):
    """If processed data exists, every stored hunk must replay exactly."""

    def test_processed_files_replay(self):
        import json

        root = Path(__file__).resolve().parents[1]
        for split in ("val", "test"):
            p = root / "data" / "processed" / f"{split}.jsonl"
            if not p.exists():
                self.skipTest("processed data not generated yet")
            n_checked = 0
            with p.open(encoding="utf-8") as f:
                for line in f:
                    rec = json.loads(line)
                    if not rec["patch_replay_exact"]:
                        self.fail(f"{split}: stored record {rec['sample_id']} not exact")
                    n_checked += 1
                    if n_checked >= 200:
                        break
            self.assertGreater(n_checked, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
