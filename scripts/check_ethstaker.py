#!/usr/bin/env python3
"""Check the real pinned deposit CLI; default exit 1 accurately reports findings."""

from eip8559.integrations.ethstaker import main

if __name__ == "__main__":
    raise SystemExit(main())
