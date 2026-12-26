"""Long-run real (inflation-adjusted) values of asset classes (issue #43)."""

from .real_value import (
    SpecRoutedProvider,
    build_asset_class,
    chain_returns,
    chain_total_return_index,
    deflate,
    real_total_return_index,
    to_annual,
    validate_sidecar,
    write_table,
)

__all__ = [
    "SpecRoutedProvider",
    "build_asset_class",
    "chain_returns",
    "chain_total_return_index",
    "deflate",
    "real_total_return_index",
    "to_annual",
    "validate_sidecar",
    "write_table",
]
