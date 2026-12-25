"""Leveraged multifamily real estate analysis, run as a module.

Usage::

    python -m assethold.modules.multifamily multifamily_2.yaml

Each positional argument without ``=`` names a YAML input in this package
folder. Results go to ``output/<name>_out.yaml`` beside the input, and the
charts to the same ``output`` folder.
"""
import os
import pathlib

from assethold.modules.multifamily import multifamily
from assethold.modules.multifamily.utilities import get_config_files


def main() -> None:
    parent_path = pathlib.Path(__file__).resolve().parent
    config_files = [
        os.path.join(parent_path, config_file) for config_file in get_config_files()
    ]
    multifamily.run_analysis(config_files)


if __name__ == "__main__":
    main()
