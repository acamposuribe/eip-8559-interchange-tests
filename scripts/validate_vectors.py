#!/usr/bin/env python3
"""Execute test cases, not standalone interchange documents."""

import sys

from eip8559.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["validate", *sys.argv[1:]]))
