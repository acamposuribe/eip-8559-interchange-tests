#!/usr/bin/env python3
"""Compatibility entrypoint; install the project first (uv sync --extra dev)."""

import sys

from eip8559.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["generate", *sys.argv[1:]]))
