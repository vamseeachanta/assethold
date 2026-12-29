"""
Daily strategy views of the shared Fidelity ledger.

Reads Fidelity CSV exports (activity history) and reconstructs current
holdings as net shares per (account, ticker).

All parsing behaviour is driven by ``config/daily_strategy.yaml`` so that
column names, action keywords, and skip-lists can be updated without touching
code when Fidelity changes its export format.

Config lookup order:
    1. ``config`` dict passed directly to ``FidelityLoader(config=...)``
    2. ``config_path`` YAML file path passed to ``FidelityLoader(config_path=...)``
    3. ``ASSETHOLD_DAILY_STRATEGY_CONFIG`` environment variable (a private file)
    4. ``<assethold-repo>/config/daily_strategy.yaml`` if present (gitignored,
       local only - personal targets never go into the public repo)
    5. ``<assethold-repo>/config/daily_strategy.example.yaml`` (fictional values)

Data-directory lookup order:
    1. ``data_dir`` argument
    2. ``loader.data_dir`` key in config
    3. ``FIDELITY_DATA_DIR`` environment variable
    4. ``$ASSETHOLD_PRIVATE_DATA_ROOT/_finance/fidelity`` (a private data checkout)
    5. ``<assethold-repo>/data/private/fidelity`` (gitignored)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from assethold.portfolio.ingest import normalize_rows, prepare_transactions
from assethold.portfolio.ledger import Ledger


@dataclass
class Position:
    """A single holding reconstructed from transaction history."""

    account: str
    account_number: str
    ticker: str
    shares: float
    tradeable: bool
    avg_cost_basis: Optional[float]


def _load_yaml(path: Path) -> dict[str, Any]:
    """Refuse to fall back silently when the selected config is unreadable."""
    import yaml

    try:
        with path.open() as stream:
            config = yaml.safe_load(stream)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError("not available: unreadable daily configuration") from exc
    if not isinstance(config, dict):
        raise ValueError("not available: invalid daily configuration")
    return config


CONFIG_ENV_VAR = "ASSETHOLD_DAILY_STRATEGY_CONFIG"


def _default_config_path() -> Path:
    """Return the daily-strategy config to use when none is passed explicitly.

    Order: ``$ASSETHOLD_DAILY_STRATEGY_CONFIG`` (a private file), then a local
    gitignored ``config/daily_strategy.yaml``, then the committed
    ``config/daily_strategy.example.yaml`` with fictional values.
    """
    env_path = os.environ.get(CONFIG_ENV_VAR)
    if env_path:
        return Path(env_path)
    # loader.py → daily_strategy/ → analysis/ → assethold/ → src/ → repo/
    config_dir = Path(__file__).parents[4] / "config"
    private = config_dir / "daily_strategy.yaml"
    if private.is_file():
        return private
    return config_dir / "daily_strategy.example.yaml"


class ComparisonLoader:
    """Create synthetic Position objects for arbitrary tickers (watchlist / compare mode)."""

    def load_tickers(self, tickers: list[str]) -> list[Position]:
        """
        Return a synthetic Position for each ticker in *tickers*.

        Positions have shares=0, tradeable=True, avg_cost_basis=None, and
        account="Watchlist" so they flow through SignalEngine without triggering
        the portfolio-weight sub-signal (portfolio_value=0 skips weight scoring).

        Args:
            tickers: List of ticker symbols (case-insensitive; normalised to upper).

        Returns:
            List of Position objects, one per ticker, sorted alphabetically.
        """
        positions = [
            Position(
                account="Watchlist",
                account_number="",
                ticker=t.upper().strip(),
                shares=0.0,
                tradeable=True,
                avg_cost_basis=None,
            )
            for t in tickers
            if t.strip()
        ]
        return sorted(positions, key=lambda p: p.ticker)


class FidelityLoader:
    """Load and parse Fidelity transaction CSV exports."""

    def __init__(
        self,
        data_dir: Optional[Path] = None,
        config: Optional[dict[str, Any]] = None,
        config_path: Optional[Path] = None,
    ):
        """
        Args:
            data_dir:    Directory containing Fidelity CSV files. Overrides config.
            config:      Loader config dict (``loader`` sub-section of the YAML).
                         When provided, no YAML file is read.
            config_path: Path to the full ``daily_strategy.yaml``. Ignored when
                         ``config`` is passed. Defaults to the repo config file.
        """
        if config is not None:
            self._cfg = config
        else:
            full = _load_yaml(config_path or _default_config_path())
            self._cfg = full.get("loader", {})

        self.data_dir = self._resolve_data_dir(data_dir)

    def load_ledger(self) -> Ledger:
        """Load all accounts, including unscored sweep cash."""
        return Ledger.load(self.data_dir, self._cfg)

    def load(self) -> list[Position]:
        """Return account positions. Cash stays separate from market tickers."""
        return self.positions(self.load_ledger())

    @staticmethod
    def positions(ledger: Ledger) -> list[Position]:
        positions = [
            Position(
                account=h.account,
                account_number=h.account_number,
                ticker=h.symbol,
                shares=h.shares,
                tradeable=not h.employee,
                avg_cost_basis=h.total_cost / h.shares,
            )
            for h in ledger.by_account.values() if h.shares
        ]
        return sorted(positions, key=lambda p: (p.account, p.ticker, p.account_number))

    def _reconstruct_positions(self, df: pd.DataFrame) -> list[Position]:
        """Support a single in-memory export through the same ledger."""
        normalized = normalize_rows(df, self._cfg)
        return self.positions(Ledger(prepare_transactions(normalized, self._cfg)))

    def _resolve_data_dir(self, explicit: Optional[Path]) -> Path:
        """Determine the Fidelity data directory from all sources."""
        if explicit is not None:
            return Path(explicit)
        cfg_dir = self._cfg.get("data_dir")
        if cfg_dir:
            return Path(cfg_dir)
        env_dir = os.environ.get("FIDELITY_DATA_DIR")
        if env_dir:
            return Path(env_dir)
        private_root = os.environ.get("ASSETHOLD_PRIVATE_DATA_ROOT")
        if private_root:
            return Path(private_root) / "_finance" / "fidelity"
        # loader.py → daily_strategy/ → analysis/ → assethold/ → src/ → repo/
        return Path(__file__).parents[4] / "data" / "private" / "fidelity"
