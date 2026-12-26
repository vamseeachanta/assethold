"""Issue #16: the data-format pages stay in step with the code they describe."""

from __future__ import annotations

from pathlib import Path

import yaml

from assethold.modules.stocks import cache
from assethold.portfolio.ingest import NORMALIZED_COLUMNS

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "docs" / "data-formats"


def _page(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def test_fidelity_page_names_every_normalized_column():
    text = _page("fidelity-csv.md")
    missing = [c for c in NORMALIZED_COLUMNS if f"`{c}`" not in text]
    assert missing == []


def test_cache_page_states_every_ttl_constant_and_its_value():
    text = _page("yfinance-cache.md")
    for name in (
        "TTL_OHLCV",
        "TTL_OHLCV_INTRADAY",
        "TTL_COMPANY_INFO",
        "TTL_INSIDER",
        "TTL_OPTIONS",
        "TTL_INSTITUTIONS",
    ):
        assert f"`{name}`" in text, name
        assert f"{getattr(cache, name)} s" in text, name


def test_daily_strategy_page_names_every_key_of_the_example_config():
    text = _page("daily-strategy-yaml.md")
    example = yaml.safe_load(
        (ROOT / "config" / "daily_strategy.example.yaml").read_text(encoding="utf-8")
    )
    keys = list(example)
    keys += [f"loader.{k}" for k in example["loader"]]
    keys += [f"scoring.{k}" for k in example["scoring"]]
    missing = [k for k in keys if f"`{k}`" not in text]
    assert missing == []


def test_pages_are_in_the_mkdocs_nav():
    nav = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    for name in ("fidelity-csv.md", "yfinance-cache.md", "daily-strategy-yaml.md"):
        assert f"data-formats/{name}" in nav, name
