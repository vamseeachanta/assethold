"""Command-line entrypoint for ``python -m assethold``.

Logging is configured first with :func:`assethold.logging_config.setup_logging`:
console at INFO and a rotating file at DEBUG in ``$ASSETHOLD_LOG_DIR``, else
``logs/`` of a source checkout, else ``./logs``.
"""

import sys

from assethold.engine import engine
from assethold.logging_config import setup_logging


def main() -> None:
    setup_logging()
    inputfile = sys.argv[1] if len(sys.argv) > 1 else None
    engine(inputfile)


if __name__ == "__main__":
    main()
