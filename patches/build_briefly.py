#!/usr/bin/env python3
"""Assemble standalone Briefly 2.9.3 HTML deliverables and run acceptance checks."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

PATCHES_DIR = Path(__file__).resolve().parent
if str(PATCHES_DIR) not in sys.path:
    sys.path.insert(0, str(PATCHES_DIR))

from part1_parade import apply_part1, apply_version  # noqa: E402
from part2_social_engine import apply_social_engine  # noqa: E402
from part2_social_ui import apply_social_ui  # noqa: E402
from externalize_payloads import externalize_payloads  # noqa: E402
from verify_briefly import verify_html  # noqa: E402


def _find_default_input() -> Path:
    """Locate inputs/app_shd6ruzly9.html from either site/ or a worktree lane."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "inputs" / "app_shd6ruzly9.html"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Could not locate inputs/app_shd6ruzly9.html in ancestor directories.")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_briefly(
    input_path: Path | None = None,
    output_dir: Path | None = None,
    browser_smoke: bool = False,
    screenshots_dir: Path | None = None,
) -> dict[str, Any]:
    """Apply Slices 1-3 in order, write index.html + briefly-2.9.3.html, and verify."""
    src_path = Path(input_path) if input_path is not None else _find_default_input()
    out_dir = Path(output_dir) if output_dir is not None else PATCHES_DIR.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    with src_path.open("r", encoding="utf-8", newline="") as fh:
        raw_html = fh.read()
    input_bytes = src_path.stat().st_size

    all_counts: dict[str, dict[str, int]] = {}

    html, counts_p1 = apply_part1(raw_html)
    all_counts["part1_parade"] = counts_p1
    part1_only_bytes = len(html.encode("utf-8")) - input_bytes

    html, counts_ver = apply_version(html)
    all_counts["part1_version"] = counts_ver

    html, counts_ui = apply_social_ui(html)
    all_counts["part2_social_ui"] = counts_ui

    html, counts_engine = apply_social_engine(html)
    all_counts["part2_social_engine"] = counts_engine

    html = externalize_payloads(html, out_dir)

    for stage, stage_counts in all_counts.items():
        for key, count in stage_counts.items():
            assert count == 1, f"{stage}.{key}: expected count == 1, got {count}"

    index_path = out_dir / "index.html"
    copy_path = out_dir / "briefly-2.9.3.html"

    with index_path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(html)
    with copy_path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(html)

    index_raw = index_path.read_bytes()
    copy_raw = copy_path.read_bytes()
    byte_identical = index_raw == copy_raw
    assert byte_identical, "index.html and briefly-2.9.3.html are not byte-identical!"

    report = verify_html(
        src_path,
        index_path,
        part1_only_bytes=part1_only_bytes,
        browser_smoke=browser_smoke,
        screenshots_dir=screenshots_dir,
    )
    report["byte_identical_copy"] = {
        "passed": byte_identical,
        "index_bytes": len(index_raw),
        "copy_bytes": len(copy_raw),
        "sha256": _sha256_bytes(index_raw),
    }
    report["replacement_counts"] = all_counts
    report["passed"] = bool(report["passed"] and byte_identical)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=None, help="Path to input app_shd6ruzly9.html")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory for index.html and briefly-2.9.3.html")
    parser.add_argument("--browser-smoke", action="store_true", help="Run full Playwright browser acceptance checks")
    parser.add_argument("--screenshots-dir", type=Path, default=None, help="Directory for accept_*.png screenshots")
    args = parser.parse_args(argv)

    report = build_briefly(
        input_path=args.input,
        output_dir=args.out_dir,
        browser_smoke=args.browser_smoke,
        screenshots_dir=args.screenshots_dir,
    )

    b = report["bytes"]
    print(f"Input bytes:       {b['input']:,}")
    print(f"Part 1 added:      {b['part1_only']:+,} bytes (limit < {b['limits']['part1_exclusive']:,})")
    print(f"Output bytes:      {b['output']:,}")
    print(f"Total growth:      {b['growth']:+,} bytes (limit < {b['limits']['total_growth_exclusive']:,})")
    print(f"Byte-identical:    {report['byte_identical_copy']['passed']} (sha256={report['byte_identical_copy']['sha256']})")
    print("Replacement counts:")
    for stage, stage_counts in report["replacement_counts"].items():
        print(f"  {stage}: {stage_counts}")
    print("\nVerification checks:")
    for chk in report["checks"]:
        print(f"  [{chk['status'].upper():7s}] {chk['name']}: {chk['detail']}")
    print(f"\nOverall passed: {report['passed']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
