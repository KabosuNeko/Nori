"""File writes that survive a crash, and small readers shared by every command."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time


def refuse_overwrite(out: str, *inputs) -> None:
    """ValueError when writing `out` would replace one of the inputs, whatever the path looks like."""
    for path in filter(None, inputs):
        same = os.path.samefile(out, path) if os.path.exists(out) and os.path.exists(path) \
            else os.path.realpath(out) == os.path.realpath(path)
        if same:
            raise ValueError(f"{out} sẽ ghi đè file đầu vào {path}; chọn tên khác")


def _replace_retry(src: str, dst: str) -> None:
    """os.replace with retries for transient Windows file locks (AV/indexer)."""
    for attempt in range(8):
        try:
            os.replace(src, dst)
            return
        except OSError as e:
            transient = (
                isinstance(e, PermissionError)
                or getattr(e, "winerror", None) in (5, 32, 33)
                or getattr(e, "errno", None) in (13, 16, 26)
            )
            if not transient or attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))


def _fsync_dir(folder: str) -> None:
    """Persist a rename on POSIX; best-effort (Windows has no directory fsync)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_text(path: str, text: str) -> None:
    folder = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _replace_retry(tmp, path)
        _fsync_dir(folder)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_json(path: str, data) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _read_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data
    except (OSError, ValueError, UnicodeDecodeError):
        return default


def _sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _sha256_file(path: str) -> str:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        return ""


def _read_clean(path: str) -> str:
    """Read a sidecar file, dropping blank lines and '#' comments."""
    with open(path, encoding="utf-8") as f:
        return "".join(
            line.rstrip() + "\n"
            for line in f
            if line.strip() and not line.lstrip().startswith("#")
        )


def _read_text_or_empty(path: str | None) -> str:
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""
