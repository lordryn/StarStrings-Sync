"""Entrypoint for `python -m starstrings_sync`."""

import sys
from starstrings_sync.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
