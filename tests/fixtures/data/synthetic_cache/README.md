# Synthetic price cache (test fixture)

`AAPL_ohlcv.csv` and `VOO_ohlcv.csv` here are **SYNTHETIC**: seeded random walks
made by `generate.py`, not market data, and they describe no real holding. The
offline smoke tests in `tests/test_projection.py` and `tests/test_performance.py`
read them so that no real cache has to be committed. Your own runtime cache
lives in the gitignored `data/stocks/cache/` (or `$ASSETHOLD_CACHE_DIR`).
