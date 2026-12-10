"""Allow ``python -m soundcontroller`` to launch the CLI or GUI."""

from __future__ import annotations

import sys

from soundcontroller.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
