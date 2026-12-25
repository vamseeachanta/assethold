# ABOUTME: Fixed interest deposit analysis module.
# ABOUTME: Exports FixedDeposit calculator for interest comparison and maturity laddering.

"""Fixed interest deposits.

``FixedDeposit`` gives simple and compound interest on a deposit, compares
deposits and builds a maturity ladder. See ``fd.py`` for the inputs and units.
"""

from assethold.modules.fixed_interest.fd import FixedDeposit

__all__ = ["FixedDeposit"]
