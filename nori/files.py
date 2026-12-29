"""File writes that survive a crash, and the report of a file that cannot be used, shared by every command."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Generator
from pathlib import Path

# What an unreadable or unwritable file raises; call() turns it into one line.
FILE_ERRORS = (OSError, ValueError, ET.ParseError, zipfile.BadZipFile, zlib.error, EOFError)


def call(command, argv: list) -> int:
    """The one place that reports a file no command could use."""
    try:
        return command(argv) or 0
    except FILE_ERRORS as e:
        print(f"LỖI: {e}", file=sys.stderr)
        return 1


def refuse_overwrite(out, *inputs) -> None:
    """ValueError when writing `out` would replace one of the inputs, whatever the path looks like."""
    for path in inputs:
        out, path = Path(out), Path(path)
        same = out.samefile(path) if out.exists() and path.exists() else out.resolve() == path.resolve()
        if same:
            raise ValueError(f"{out} sẽ ghi đè file đầu vào {path}; chọn tên khác")


def replace(src, dst) -> None:
    """os.replace that outlasts a scanner holding the file for a moment, then persists the rename."""
    for attempt in range(8):
        try:
            Path(src).replace(dst)
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))
    if os.name == "posix":
        folder = os.open(Path(dst).absolute().parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


@contextlib.contextmanager
def replacing(path) -> Generator[Path]:
    """A temporary file beside `path`, moved into its place only when the block ends without an error."""
    folder = Path(path).absolute().parent
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    os.close(fd)
    tmp = Path(name)
    try:
        yield tmp
        with tmp.open("r+b") as f:
            os.fsync(f.fileno())
        replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # already gone after the rename


def write_text(path, text: str) -> None:
    with replacing(path) as tmp:
        tmp.write_text(text, encoding="utf-8")


def write_json(path, data) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_json(path, default=None):
    """`default` when the file is missing or not JSON."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return default


def is_recorded(path: Path, record: Path) -> bool:
    """`record` is the output of sha256sum; the names in it may have moved since."""
    return sha256(path.read_bytes()) in record.read_text(encoding="utf-8")


def sha256(data) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()
