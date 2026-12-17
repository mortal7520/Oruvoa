"""File or stdin JSON in, UTF-8 JSON out. No web server required."""
import argparse
import base64
import io
import json
from pathlib import Path
import sqlite3
import sys
import zipfile

from . import run


def _save_proof(path, result):
    reader, private = result["reader"], result["private"]
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as files:
        files.writestr("reader/draft.txt", reader["text"].encode())
        files.writestr("reader/draft.epub", base64.b64decode(reader["epub_base64"], validate=True))
        if result["sample"]:
            trial = result["sample"]
            files.writestr("trial/sample.txt", trial["text"] + "\n\n" + trial["question"])
        files.writestr("private/review.json", json.dumps(private["review"], ensure_ascii=False))
        if private["changes"]:
            files.writestr("private/changes.docx", base64.b64decode(private["changes"], validate=True))
    with path.open("xb") as stream:
        stream.write(data.getbuffer())
    return dict(ok=True, revision=reader["revision"], release=reader["release"], private_zip=str(path))


def main():
    p = argparse.ArgumentParser(prog="python -m oruvoa")
    p.add_argument("--book", required=True)
    p.add_argument("--file", type=Path)
    p.add_argument("--edition", type=Path, help="New private proof ZIP. Never share the whole archive.")
    args = p.parse_args()
    try:
        raw = args.file.read_bytes() if args.file else sys.stdin.buffer.read()
        req = json.loads(raw.decode("utf-8-sig"))
        if args.edition and (not isinstance(req, dict) or req.get("op") != "proof"):
            raise ValueError("--edition requires proof")
        result = run(args.book, req)
        if args.edition and result["ok"]:
            result = _save_proof(args.edition, result)
    except (KeyError, TypeError, AttributeError, ValueError, OSError, sqlite3.Error) as exc:
        result = dict(ok=False, error=str(exc))
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode())
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
