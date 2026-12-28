"""File writes that survive a crash, shared by every command."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

# What an unreadable or unwritable file raises; __main__ turns it into one line.
FILE_ERRORS = (OSError, ValueError, ET.ParseError, zipfile.BadZipFile, zlib.error, EOFError)


def refuse_overwrite(out, *inputs) -> None:
    """ValueError when writing `out` would replace one of the inputs, whatever the path looks like."""
    for path in inputs:
        same = (
            os.path.samefile(out, path)
            if os.path.exists(out) and os.path.exists(path)
            else os.path.realpath(out) == os.path.realpath(path)
        )
        if same:
            raise ValueError(f"{out} sẽ ghi đè file đầu vào {path}; chọn tên khác")


def replace(src: str, dst: str) -> None:
    """os.replace that outlasts a scanner holding the file for a moment, then persists the rename."""
    for attempt in range(8):
        try:
            os.replace(src, dst)
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))
    if os.name == "posix":
        folder = os.open(os.path.dirname(os.path.abspath(dst)), os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


def write_text(path, text: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):  # gone when only the last fsync failed
            os.unlink(tmp)
        raise


def write_json(path, data) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_json(path, default=None):
    """`default` when the file is missing or not JSON."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError, ValueError:
        return default


def is_recorded(path: Path, record: Path) -> bool:
    """`record` is the output of sha256sum; the names in it may have moved since."""
    return sha256(path.read_bytes()) in record.read_text(encoding="utf-8")


def sha256(data) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()
