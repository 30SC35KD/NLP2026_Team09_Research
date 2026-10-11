#!/usr/bin/env python3
"""Download APRIL raw JSONL files from Hugging Face with hash manifest.

Uses only the standard library so that no environment install is required.

Usage:
    python scripts/download_raw.py --splits val test
    python scripts/download_raw.py --splits val test --include train/tme_train.jsonl
    python scripts/download_raw.py --all          # everything incl. 1.4GB thme_train
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

REPO = "uw-math-ai/APRIL"
REVISION = "main"  # resolved to a commit sha below for reproducibility

SPLIT_FILES = {
    "val": ["lme_val.jsonl", "mlme_val.jsonl", "thme_val.jsonl", "tme_val.jsonl"],
    "test": ["lme_test.jsonl", "mlme_test.jsonl", "thme_test.jsonl", "tme_test.jsonl"],
    "train": [
        "lme_train.jsonl",
        "mlme_train.jsonl",
        "thme_train.jsonl",
        "tme_train.jsonl",
    ],
}

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "manifests" / "download_manifest.json"


def api_get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode())


def resolve_commit() -> str:
    meta = api_get(f"https://huggingface.co/api/datasets/{REPO}")
    return meta["sha"]


def remote_sizes(commit: str) -> dict[str, int]:
    url = f"https://huggingface.co/api/datasets/{REPO}/tree/{commit}?recursive=true"
    out = {}
    for item in api_get(url):
        if item.get("type") == "file":
            out[item["path"]] = item.get("size", -1)
    return out


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(commit: str, relpath: str, dest: Path) -> dict:
    url = f"https://huggingface.co/datasets/{REPO}/resolve/{commit}/{relpath}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tmp = dest.with_suffix(dest.suffix + ".part")
    digest = hashlib.sha256()
    n = 0
    req = urllib.request.Request(url, headers={"User-Agent": "april-phase0/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r, tmp.open("wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            digest.update(chunk)
            n += len(chunk)
            print(f"\r  {relpath}: {n/1e6:8.1f} MB", end="", flush=True)
    tmp.replace(dest)
    print(f"\r  {relpath}: {n/1e6:8.1f} MB in {time.time()-t0:5.1f}s")
    return {
        "path": relpath,
        "url": url,
        "bytes": n,
        "sha256": digest.hexdigest(),
        "local": str(dest.relative_to(ROOT)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", nargs="*", default=["val", "test"])
    ap.add_argument("--include", nargs="*", default=[], help="extra repo-relative files")
    ap.add_argument("--all", action="store_true", help="download every split file")
    ap.add_argument("--force", action="store_true", help="re-download existing files")
    args = ap.parse_args()

    commit = resolve_commit()
    sizes = remote_sizes(commit)
    print(f"repo={REPO} commit={commit}")

    wanted: list[tuple[str, str]] = []  # (split, relpath)
    if args.all:
        for split, files in SPLIT_FILES.items():
            wanted += [(split, f"{split}/{f}") for f in files]
    else:
        for split in args.splits:
            for f in SPLIT_FILES.get(split, []):
                wanted.append((split, f"{split}/{f}"))
    for rel in args.include:
        wanted.append((rel.split("/")[0], rel))

    records = []
    if MANIFEST.exists():
        records = json.loads(MANIFEST.read_text())["files"]

    for split, rel in wanted:
        dest = RAW / rel
        expected = sizes.get(rel)
        if dest.exists() and not args.force:
            actual = dest.stat().st_size
            ok = expected in (-1, None) or actual == expected
            print(f"  {rel}: exists ({actual/1e6:.1f} MB) size_match={ok}")
            entry = {
                "path": rel,
                "bytes": actual,
                "sha256": sha256_of(dest),
                "local": str(dest.relative_to(ROOT)),
                "size_match": ok,
            }
        else:
            entry = download(commit, rel, dest)
            entry["size_match"] = expected in (-1, None) or entry["bytes"] == expected
        records = [r for r in records if r["path"] != rel]
        records.append(entry)

    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(
        json.dumps(
            {
                "repo": REPO,
                "commit": commit,
                "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "files": sorted(records, key=lambda r: r["path"]),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    print(f"wrote {MANIFEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
