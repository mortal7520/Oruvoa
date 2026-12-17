"""File or stdin JSON in, UTF-8 JSON out. No web server required."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from . import run


def main():
    p = argparse.ArgumentParser(prog="python -m oruvoa")
    p.add_argument("--book", required=True)
    p.add_argument("--file", type=Path)
    args = p.parse_args()
    try:
        raw = args.file.read_bytes() if args.file else sys.stdin.buffer.read()
        result = run(args.book, json.loads(raw.decode("utf-8-sig")))
    except (KeyError, TypeError, AttributeError, ValueError, OSError, sqlite3.Error) as exc:
        result = dict(ok=False, error=str(exc))
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode())
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
