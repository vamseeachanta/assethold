"""Leveraged multifamily real estate analysis.

``MultiFamily`` (``multifamily_analysis.py``) takes a YAML project (purchase
price, unit mix, expenses, loan, partnership terms) and adds the yearly GPR,
vacancy, expenses, NOI, loan payments, cash flows, IRR and equity multiple.
``operating_metrics.py`` gives the rent roll, going-in cap rate and expense
ratios; ``multifamily_stress.py`` runs the sensitivity cases.

Usage::

    python -m assethold.modules.multifamily multifamily_2.yaml

or, from Python, ``multifamily.run_analysis([path_to_yaml])``.
"""

# Version of package
__version__ = "0.1.5"
