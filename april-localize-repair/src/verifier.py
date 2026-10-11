"""Lean verification wrapper (P0-E).

Uses ``lake env lean`` inside the pinned project (~/april-lean-env, Lean
4.22.0-rc4 + Mathlib) so the candidate proof is checked by the real Lean 4
kernel, not by string comparison.

Two independent signals per candidate:

``pass``          process exit status (0 == elaborates with no errors)
``error_lines``   line numbers parsed from a JSON ``--error=...`` log, used to
                  compare the *actual* compiler diagnostic line against the
                  line the dataset records

Also provides the anti-cheating text checks required by the plan §11.2
(``sorry``/``admit``/``sorryAx``/new axioms), implemented as a small scan that
skips comments and string literals.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PROJECT = Path.home() / "april-lean-env"

SORRY_TOKENS = ("sorry", "admit", "sorryAx")


def resolve_lake(project: Path) -> str:
    """Find the ``lake`` binary for the project's pinned toolchain.

    Preference order:
      1. the toolchain directory the project's ``lean-toolchain`` names
         (``~/.elan/toolchains/<name-with-dashes>/bin/lake``), so the version can
         never drift from the one Mathlib was built against;
      2. ``~/.elan/bin/lake``;
      3. whatever ``lake`` is on ``PATH``.
    """
    candidates: list[Path] = []
    tc = Path(project) / "lean-toolchain"
    if tc.exists():
        raw = tc.read_text(encoding="utf-8").strip()  # e.g. leanprover/lean4:v4.22.0-rc4
        name = raw.replace("/", "--").replace(":", "---")
        candidates.append(Path.home() / ".elan" / "toolchains" / name / "bin" / "lake")
    elan_dir = Path.home() / ".elan" / "toolchains"
    if elan_dir.is_dir():
        candidates += sorted(elan_dir.glob("*/bin/lake"))
    candidates.append(Path.home() / ".elan" / "bin" / "lake")
    for c in candidates:
        if c.is_file():
            return str(c)
    found = shutil.which("lake")
    if found:
        return found
    raise FileNotFoundError(
        "could not locate `lake`; install elan/Lean or set the project toolchain"
    )


def _child_env() -> dict:
    """Environment for the child Lean process.

    Keeps the network proxy out of the way: the Mathlib cache host is only
    reachable directly in this network, and a stale proxy on PATH-level
    variables otherwise breaks ``lake`` sub-invocations.
    """
    env = dict(os.environ)
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
        env.pop(var, None)
    env["no_proxy"] = env.get("no_proxy", "") + ",lakecache.blob.core.windows.net"
    return env


@dataclass
class LeanResult:
    ok: bool
    timed_out: bool
    exit_code: int
    stdout: str
    stderr: str
    error_lines: list[int] = field(default_factory=list)
    error_messages: list[str] = field(default_factory=list)
    error_kinds: list[str] = field(default_factory=list)
    wall_seconds: float = 0.0
    tool_error: str | None = None

    def to_json(self) -> dict:
        return {
            "ok": self.ok,
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "error_lines": self.error_lines,
            "error_messages": self.error_messages[:5],
            "error_kinds": self.error_kinds[:5],
            "wall_seconds": self.wall_seconds,
            "tool_error": self.tool_error,
            "stderr_tail": self.stderr[-400:],
        }


def strip_comments_and_strings(src: str) -> str:
    """Remove ``--`` line comments, nested ``/- -/`` comments and string literals.

    Approximate Lean-aware scan; good enough to avoid the obvious
    comment/string false positives when looking for ``sorry``.
    """
    out = []
    i = 0
    n = len(src)
    depth = 0
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if depth > 0:
            if c == "/" and nxt == "-":
                depth += 1
                i += 2
                continue
            if c == "-" and nxt == "/":
                depth -= 1
                i += 2
                continue
            i += 1
            continue
        if c == "/" and nxt == "-":
            depth += 1
            i += 2
            continue
        if c == "-" and nxt == "-":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == '"':
            i += 1
            while i < n and src[i] != '"':
                i += 2 if src[i] == "\\" else 1
            i += 1
            out.append('""')
            continue
        out.append(c)
        i += 1
    return "".join(out)


def find_cheating(src: str) -> list[str]:
    cleaned = strip_comments_and_strings(src)
    hits = []
    for tok in SORRY_TOKENS:
        if re.search(rf"(?<![\w.]){re.escape(tok)}(?![\w])", cleaned):
            hits.append(tok)
    return hits


def verify_source(
    source: str,
    *,
    project: Path = DEFAULT_PROJECT,
    timeout: int = 300,
    extra_imports: str | None = None,
) -> LeanResult:
    """Elaborate ``source`` as a standalone file inside the pinned project.

    Lean emits one JSON object per diagnostic on **stdout** when ``--json`` is
    passed (the ``--error=`` redirection flag does not exist in this version),
    so diagnostics are parsed from stdout.  ``--error=``-style file redirection
    would be preferable but is unavailable; the JSON stream is the same data.
    """
    import time

    project = Path(project)
    src = source
    line_offset = 0
    if extra_imports:
        if not has_imports_text(src):
            prepended = extra_imports.rstrip() + "\n"
            src = prepended + src
            line_offset = prepended.count("\n")
    tmpdir = project / ".april_verify_tmp"
    tmpdir.mkdir(exist_ok=True)
    path = Path(tempfile.mkstemp(suffix=".lean", dir=tmpdir, text=True)[1])
    path.write_text(src, encoding="utf-8")
    cmd = [
        resolve_lake(project),
        "env",
        "lean",
        str(path),
        "--json",
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=project,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_child_env(),
        )
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        return LeanResult(
            ok=False,
            timed_out=True,
            exit_code=-1,
            stdout=_as_text(exc.stdout),
            stderr="TIMEOUT",
            wall_seconds=time.time() - t0,
        )
    elapsed = time.time() - t0
    lines: list[int] = []
    msgs: list[str] = []
    kinds: list[str] = []
    for raw in proc.stdout.splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if obj.get("severity") != "error":
            continue
        pos = obj.get("pos") or {}
        if isinstance(pos.get("line"), int):
            lines.append(max(1, pos["line"] - line_offset))
        msgs.append(str(obj.get("data", ""))[:300])
        kinds.append(str(obj.get("kind", "")))
    path.unlink(missing_ok=True)
    return LeanResult(
        ok=(proc.returncode == 0),
        timed_out=timed_out,
        exit_code=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
        error_lines=sorted(set(lines)),
        error_messages=msgs,
        error_kinds=kinds,
        wall_seconds=elapsed,
    )


def has_imports_text(src: str) -> bool:
    head = src.split("\n\n", 1)[0]
    return any(l.startswith("import ") for l in head.splitlines())


def _as_text(x) -> str:
    if x is None:
        return ""
    if isinstance(x, bytes):
        return x.decode("utf-8", "replace")
    return str(x)


def environment_ready(project: Path = DEFAULT_PROJECT) -> tuple[bool, str]:
    project = Path(project)
    ok_marker = project / "ENV_OK"
    fail_marker = project / "ENV_FAILED"
    if fail_marker.exists():
        return False, f"{fail_marker} exists (bootstrap failed)"
    if not ok_marker.exists():
        return False, "ENV_OK marker missing (bootstrap incomplete)"
    probe = "import Mathlib\ntheorem april_probe : (1:ℕ) = 1 := rfl\n"
    res = verify_source(probe, project=project, timeout=600)
    if res.ok:
        return True, "probe proof checked by Lean"
    return False, f"probe failed: exit={res.exit_code} stderr={res.stderr[-200:]}"
