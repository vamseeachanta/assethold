# ABOUTME: Two-panel bar chart: base real return with scenario whiskers; price vs anchor.
# ABOUTME: Okabe-Ito colour-blind-safe colours, one axis per panel, source under the chart.
"""Summary chart for the asset-value projection (issue #44)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from assethold.modules.asset_value.projection import NET, return_key, summarise

# Okabe and Ito (2008), "Color Universal Design", colour-blind-safe palette.
BLUE = "#0072B2"
ORANGE = "#E69F00"
GREY = "#999999"


def write_chart(rows: list[dict[str, Any]], out: str | Path, *, source_note: str) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    summary = summarise(rows)
    basis = "net of fees and tax" if return_key(rows) == NET else "gross"
    names = list(summary)
    x = range(len(names))
    base = [summary[n]["base_pct_per_yr"] for n in names]
    lo = [b - summary[n]["low_pct_per_yr"] for n, b in zip(names, base)]
    hi = [summary[n]["high_pct_per_yr"] - b for n, b in zip(names, base)]
    gaps = [summary[n]["price_vs_anchor_pct"] for n in names]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 7), sharex=True)
    ax1.bar(x, base, color=BLUE, yerr=[lo, hi], capsize=4, ecolor="black")
    ax1.axhline(0, color="black", linewidth=0.8)
    ax1.set_ylabel("Real return, base scenario (%/yr)")
    ax1.set_title(f"10-year real returns, {basis} (whiskers span all scenarios)")

    ax2.bar(x, [g if g is not None else 0.0 for g in gaps],
            color=[ORANGE if g is not None else GREY for g in gaps])
    for i, g in enumerate(gaps):
        if g is None:
            ax2.annotate("no price anchor", (i, 0), ha="center", va="bottom", fontsize=8)
    ax2.axhline(0, color="black", linewidth=0.8)
    ax2.set_ylabel("Price vs fundamental anchor (%)")
    ax2.set_xticks(list(x))
    ax2.set_xticklabels(names)

    fig.text(0.01, 0.01, f"Source: {source_note}. General education, not investment advice.", fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=120)
    plt.close(fig)
    return out
