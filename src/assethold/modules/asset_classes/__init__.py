"""Long-run real (inflation-adjusted) values of asset classes (issue #43)."""

from .real_value import (
    SpecRoutedProvider,
    bill_index_from_yields,
    bond_index_from_yields,
    build_asset_class,
    chain_returns,
    chain_total_return_index,
    deflate,
    equity_total_return_index,
    par_bond_return,
    real_total_return_index,
    to_annual,
    validate_sidecar,
    write_table,
)

__all__ = [
    "SpecRoutedProvider",
    "bill_index_from_yields",
    "bond_index_from_yields",
    "build_asset_class",
    "chain_returns",
    "chain_total_return_index",
    "deflate",
    "equity_total_return_index",
    "par_bond_return",
    "real_total_return_index",
    "to_annual",
    "validate_sidecar",
    "write_table",
]
