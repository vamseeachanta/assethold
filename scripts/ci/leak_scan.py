#!/usr/bin/env python3
"""Leak scan for this public repository.

Fails (exit 1) when a tracked file:

* holds the repository owner's email address (any address whose local part
  contains the owner's surname; GitHub noreply addresses are allowed), or
* sits under a path that was moved to private storage on 2026-11-15 or
  2026-12-25 (raw broker emails, data-room files, personal brokerage reports,
  targets and caches, personal business, land and property documents, chat
  exports, and any PDF or office document), or
* is a sensitive test fixture or example input without a SYNTHETIC marker,
  or contains a machine-local path in a stock result, or
* contains any literal listed in the ``LEAK_SCAN_EXTRA_PATTERNS`` environment
  variable (one per line, case-insensitive). CI fills it from a repository
  secret so that private names and numbers (for example the names of private
  repositories and account numbers) never have to be written into this public
  tree.

Use a leading # SYNTHETIC comment, a synthetic: true field, or a SYNTHETIC
source column in CSV. For a numeric matrix, tag the date header (SYNTHETIC).
A marker documents intent. Reviewers still need to check the data itself.

The scanner scans its own source too: its email pattern is assembled at run
time, so the file does not match itself.

Standard library only. Usage: ``python scripts/ci/leak_scan.py [repo_root]``.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

# Built by concatenation so this file never matches its own pattern.
_SURNAME = "ach" + "anta"
OWNER_EMAIL_RE = re.compile(
    rb"[A-Za-z0-9._%+-]*" + _SURNAME.encode() + rb"[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
ALLOWED_EMAIL_DOMAINS = {b"users.noreply.github.com"}

# Paths moved to private storage (2026-11-15 and 2026-12-25). A tracked file
# under any of these fails. Only rules whose names carry nothing private are
# written out here; the rest are in RESERVED_DIGESTS_FILE below.
FORBIDDEN_PATH_PREFIXES = (
    "data/sandsig-cre-listings/",
    "data/loopnet/",
    "data/stocks/cache/",
    "data/gis/portal_status/",
    "reports/daily-strategy/",
    "config/daily_strategy.yaml",
    "config/targets.yaml",
    "tests/modules/stocks/data/clients/",
    "docs/business/",
    "docs/domain/build_wealth_series/",
    "docs/domain/realestate/re_singlefamily/loans/",
    "docs/domain/realestate/re_multifamily/examples/",
    "docs/domain/realestate/re_multifamily/dfw/",
    "data/private/",
)
FORBIDDEN_PATH_SUFFIXES = ("_conversations.md",)
FORBIDDEN_PATH_SUBSTRINGS = ("whatsapp chat with",)
# Office documents and PDFs are third-party or personal papers, never code or
# synthetic fixtures. None may be tracked anywhere in this repository.
FORBIDDEN_DOCUMENT_SUFFIXES = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".jfif")
# Single files removed on 2026-11-15 or 2026-12-25 that no rule above covers.
FORBIDDEN_PATHS = frozenset(
    {
        "docs/plans/reviews/2026-09-22-plan-90-adversarial-review.md",
        "docs/session-handoffs/2026-09-22-issue-90-dual-basis-valuation-exit.md",
        # Third-party images removed on 2026-12-25 (not ours to publish).
        "docs/_lib/stocks/legacy_files/13_lessons_from_warren_buffett.jpg",
        "docs/_lib/stocks/legacy_files/1896-2016_DJIA.jpg",
        "docs/_lib/stocks/legacy_files/cre_cap_rate_125xdscr.jpg",
        "docs/_lib/stocks/legacy_files/evaluate_multifamily.jpg",
        "docs/_lib/stocks/legacy_files/valuation_handbook.jpg",
        "docs/domain/realestate/operating_statement_analysis.jpg",
        "docs/domain/realestate/re_multifamily/building_materials.jpg",
        "docs/domain/realestate/re_multifamily/crow_eats_crow.jpg",
        "docs/domain/realestate/re_multifamily/interest_rates.gif",
        "docs/domain/realestate/re_multifamily/real_estate_holdings.jpg",
    }
)

# Reserved paths whose own names identify private property, places or people.
# The file holds the SHA-256 (hex, of the UTF-8 path) of each reserved file
# path and of each reserved folder prefix (ending in "/"). A tracked file fails
# when its path, or any of its parent folders, has a listed digest. The names
# themselves are kept in private storage, so this public file reveals nothing.
RESERVED_DIGESTS_FILE = Path(__file__).resolve().with_name("reserved_paths.sha256")


def _load_reserved_digests() -> frozenset[str]:
    if not RESERVED_DIGESTS_FILE.is_file():
        return frozenset()
    lines = RESERVED_DIGESTS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.split()[0].lower() for line in lines if line.strip() and not line.startswith("#")
    )


RESERVED_DIGESTS = _load_reserved_digests()


def path_digest(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8")).hexdigest()


def is_reserved_digest(digest: str) -> bool:
    return digest.lower() in RESERVED_DIGESTS


def _reserved_by_digest(path: str) -> bool:
    if is_reserved_digest(path_digest(path)):
        return True
    parts = path.split("/")
    return any(
        is_reserved_digest(path_digest("/".join(parts[:i]) + "/")) for i in range(1, len(parts))
    )


EXTRA_PATTERNS_ENV = "LEAK_SCAN_EXTRA_PATTERNS"

# Match field names, not prose. A public ticker or quote by itself is not a
# holding. Include Python fixture literals and keyword arguments as well as
# mapping keys and CSV headers. Keep this check independent of private patterns.
_FIELD = (
    rb"parcel(?:[ _](?:id|number|area))?|land(?:[ _]area)?(?:[ _](?:acres|sqft))?|"
    rb"lot_size(?:_sqft)?|area_sqft|acres|acreage|survey(?:[ _](?:id|number|calls))?|"
    rb"(?:deed|alta)_calls|frontage_ft|assessed_value|street_name|zip_code|postal_code|"
    rb"property_id|stations|depths|bearing|(?:\w+_)?address(?:[ _]line[12]?)?|street|"
    rb"(?:min_|max_|center_)?(?:lat(?:itude)?|lon(?:gitude)?|lng)|coordinates|bbox|centroid|"
    rb"holdings?(?:_csv)?|positions?|shares(?:[ _](?:held|owned))?|share_count|quantity|qty|"
    rb"cost[ _]basis|avg_cost|market_value|portfolio_value|weights|transactions|"
    rb"accounts?|account[ _](?:number|id)|target_allocation"
)
FIELD_RE = re.compile(rb"""\b(?:%s)\b["']?\s*[:=](?!=)""" % _FIELD, re.I)
CSV_FIELD_RE = re.compile(rb"""(?:^|,)\s*["']?(?:%s)["']?\s*(?:,|$)""" % _FIELD, re.I | re.M)

# A quadrant bearing is distinctive even in positional tuples. Plain "calls"
# also occurs in option chains and mock call counters.
GEOMETRY_RE = re.compile(rb"""\bParcel\s*\(|["'][NS]\s*\d[^,\r\n]{0,24}[EW]["']""", re.I)
MARKER_RE = re.compile(
    rb"""(?:^\s*|#\s*|^["']{3})SYNTHETIC\b(?!\s*[:=])"""
    rb"""|\bsynthetic["']?\s*:\s*true\b|\b(?:source|provenance)["']?\s*:\s*["']?SYNTHETIC\b"""
    rb"""|,\s*"?SYNTHETIC"?(?:,|\s*$)|\(SYNTHETIC\)(?:,|\s*$)""",
    re.M | re.I,
)
LOCAL_PATH_RE = re.compile(rb"""(?:^|[\s"'])(?:[a-z]:[\\/]|/(?:home|Users)/|\\\\)""", re.I)


def needs_marker(path: str, data: bytes) -> bool:
    """Check a repository-relative Git path (str) and raw file bytes, even if empty."""
    if not isinstance(path, str) or not isinstance(data, bytes):
        raise TypeError("expected a text path and file bytes")
    if "\0" in path or any(part in {"", ".", ".."} for part in path.split("/")):
        raise ValueError("expected a repository-relative Git path")
    path = path.lower()
    if (
        path.startswith("examples/workflows/")
        and "/outputs/" not in path
        and path.endswith((".yaml", ".yml", ".csv", ".json"))
    ):
        return True
    fixture = path.startswith(("tests/", "examples/", "fixtures/", "src/assethold/base_configs/"))
    example_config = ".example." in path or (path.startswith("config/") and "example" in path)
    if not (fixture or example_config):
        return False
    if path.endswith(".csv"):
        # A UTF-8 BOM precedes the first header in some spreadsheet exports.
        data = data.removeprefix(b"\xef\xbb\xbf")
        return bool(CSV_FIELD_RE.search(data))
    return bool(FIELD_RE.search(data) or GEOMETRY_RE.search(data))


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def path_findings(paths: list[str]) -> list[str]:
    findings = []
    for p in paths:
        if (
            p in FORBIDDEN_PATHS
            or p.startswith(FORBIDDEN_PATH_PREFIXES)
            or p.endswith(FORBIDDEN_PATH_SUFFIXES)
            or p.lower().endswith(FORBIDDEN_DOCUMENT_SUFFIXES)
            or any(s in p.lower() for s in FORBIDDEN_PATH_SUBSTRINGS)
            or _reserved_by_digest(p)
        ):
            findings.append(f"{p}: path is reserved for private storage")
    return findings


def content_findings(path: str, data: bytes, extra: list[bytes]) -> list[str]:
    findings = []
    if needs_marker(path, data) and not MARKER_RE.search(data):
        findings.append(f"{path}: missing SYNTHETIC marker")
    if (
        path.startswith("tests/modules/stocks/")
        and "/results/" in path
        and LOCAL_PATH_RE.search(data)
    ):
        findings.append(f"{path}: machine-local path")
    for m in OWNER_EMAIL_RE.finditer(data):
        if m.group(1).lower() not in ALLOWED_EMAIL_DOMAINS:
            findings.append(f"{path}: owner email address")
            break
    lowered = data.lower()
    for i, pat in enumerate(extra, start=1):
        if pat in lowered:
            findings.append(f"{path}: matches private pattern #{i}")
    return findings


def load_extra_patterns() -> list[bytes]:
    raw = os.environ.get(EXTRA_PATTERNS_ENV, "")
    return [line.strip().lower().encode("utf-8") for line in raw.splitlines() if line.strip()]


def scan(root: Path) -> list[str]:
    paths = tracked_files(root)
    extra = load_extra_patterns()
    findings = path_findings(paths)
    for p in paths:
        full = root / p
        if not full.is_file():
            findings.append(f"{p}: not available (missing file)")
            continue
        findings.extend(content_findings(p, full.read_bytes(), extra))
    return findings


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path.cwd()
    findings = scan(root)
    extra_count = len(load_extra_patterns())
    if findings:
        print(f"Leak scan FAILED: {len(findings)} finding(s)")
        for f in findings:
            print(f"  {f}")
        return 1
    print(f"Leak scan passed ({extra_count} private pattern(s) loaded).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
