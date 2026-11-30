#!/usr/bin/env python3
"""Run backup regression clients inside the same disposable CI database service."""
import os
from pathlib import Path
import subprocess
import sys


def main():
    tool = Path(sys.argv[0]).name
    command = ["docker", "exec", "-i", "-e", "PGUSER", "-e", "PGPASSWORD",
               "-e", "PGDATABASE", os.environ["TEST_PG_SERVICE"], tool]
    if tool == "pg_dump":
        return subprocess.run(command + sys.argv[1:]).returncode
    if tool == "pg_restore":
        # The archive is on the runner. Stream it to pg_restore's stdin.
        with open(sys.argv[-1], "rb") as archive:
            return subprocess.run(command + sys.argv[1:-1], stdin=archive).returncode
    raise ValueError("Expected pg_dump or pg_restore")


if __name__ == "__main__":
    sys.exit(main())
