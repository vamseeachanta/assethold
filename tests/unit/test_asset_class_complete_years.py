"""Complete-year annual tables and the FRED fetch header (issues #42, #43).

Unit-level so the unit coverage gate counts these paths; fixtures are SYNTHETIC.
"""

from __future__ import annotations

import pandas as pd

from assethold.modules.asset_classes import real_value as rv


class _FixtureProvider:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def get_series(self, series_id, start=None, end=None):
        self.calls.append(series_id)
        return self.data[series_id]


def test_to_annual_complete_only_drops_a_partial_year():
    # Quarterly index, last year has three of four quarters (as FRED USSTHPI
    # on 25 Dec 2026): year-end "last" would report the third quarter as
    # the year's close. With complete_only the partial year is dropped.
    idx = pd.date_range("2000-01-01", periods=11, freq="QS")
    s = pd.Series([float(i) for i in range(11)], index=idx)
    assert rv.to_annual(s, how="last").tolist() == [3.0, 7.0, 10.0]
    out = rv.to_annual(s, how="last", complete_only=True)
    assert out.tolist() == [3.0, 7.0]
    assert [d.year for d in out.index] == [2000, 2001]


def test_build_asset_class_drops_partial_last_year_of_any_input():
    # Quarterly price complete through 2001; monthly CPI only to November 2001.
    px = pd.Series(
        [100.0, 101.0, 102.0, 110.0, 111.0, 112.0, 113.0, 121.0],
        index=pd.date_range("2000-01-01", periods=8, freq="QS"),
    )
    cpi = pd.Series(100.0, index=pd.date_range("2000-01-01", periods=23, freq="MS"))
    provider = _FixtureProvider({"PX": px, "CPI": cpi})
    spec = {
        "asset_class": "synthetic_house_prices",
        "price": {"series_id": "PX", "source": "fixture", "url": "https://example.org/px"},
        "income": None,
        "income_note": "price only",
        "deflator": {"series_id": "CPI", "source": "fixture", "url": "https://example.org/cpi"},
        "units": "real price index, base 100",
        "licence": "synthetic",
    }
    table, sidecar = rv.build_asset_class(spec, provider, retrieval_date="2026-12-25")
    assert [d.year for d in table.index] == [2000]
    assert "complete calendar years only" in sidecar["method"]


def test_default_fetcher_sends_a_product_version_user_agent(monkeypatch):
    # FRED drops requests whose User-Agent is a bare token such as
    # "assethold-public-data" (read timeout, 25 Dec 2026) and answers
    # "product/version (+url)". The default fetcher must send that form.
    import re
    import urllib.request

    from assethold.modules.public_data import providers

    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"observation_date,X\n2000-01-01,1\n"

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    providers.urllib_fetch_text("https://fred.stlouisfed.org/graph/fredgraph.csv?id=X")
    assert re.match(r"^assethold/\d+\.\d+(\.\d+)? \(\+https://\S+\)$", seen["ua"])
