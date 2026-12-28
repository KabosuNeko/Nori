"""Books, a stand-in model and command runs shared by the tests. No network, no book content."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from sample import make_sample

from nori import __main__, model
from nori.epub import Book
from nori.model import Backend
from nori.support import Support, parse_cast, parse_glossary
from nori.translate import Job


def page(body, head="<title>t</title>", declaration="<?xml version='1.0' encoding='utf-8'?>"):
    return f"{declaration}<html xmlns='http://www.w3.org/1999/xhtml'><head>{head}</head><body>{body}</body></html>"


def make_book(path, pages=None, extra=None):
    """The sample book with some pages replaced; `pages` maps chap1/chap2 to text or bytes."""
    make_sample(path, "en")
    entries = read_zip(path)
    for name, data in (pages or {}).items():
        entries[f"OEBPS/{name}.xhtml"] = data.encode() if isinstance(data, str) else data
    entries.update(extra or {})
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)


def read_zip(path) -> dict:
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


class FakeModel:
    """Replaces model.ask: puts [VI] before every block and answers a review with `review`."""

    def __init__(self, review='{"errors": []}', reply=None):
        self.review, self.reply = review, reply
        self.calls = []  # (system, user)
        self.sent = []  # every block; "QA" for a review

    def __call__(self, backend, system, user, **options):
        self.calls.append((system, user))
        if user.startswith("SOURCE:"):
            self.sent.append("QA")
            return self.review
        blocks = json.loads(user)["b"] if options.get("json_mode") else [user]
        self.sent += blocks
        if self.reply:
            return self.reply(blocks)
        translated = ["[VI] " + block for block in blocks]
        return json.dumps({"t": translated}) if options.get("json_mode") else translated[0]

    def notes(self, i):
        return json.loads(self.calls[i][1]).get("ctx", "")

    @contextlib.contextmanager
    def active(self):
        with mock.patch.object(model, "ask", self), mock.patch("time.sleep"):
            yield self


class BookCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def job(self, *pages, src="en", glossary="", cast="", instructions="", **options) -> Job:
        """A book whose spine is c1, c2, ... with these pages."""
        names = [f"c{i}" for i in range(1, len(pages) + 1)]
        support = Support(parse_glossary(glossary), parse_cast(cast), instructions, glossary)
        return Job(
            Book({n: p.encode() for n, p in zip(names, pages, strict=True)}, names),
            Backend(),
            src,
            support,
            self.dir / "cache",
            **options,
        )

    def run_command(self, main, *argv, fake=None):
        """(exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with (fake or FakeModel()).active(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = __main__.call(main, [str(a) for a in argv])
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue(), err.getvalue()


def chunk_words(words):
    """Smaller requests, so a short text needs several."""
    provider = model.PROVIDERS["openrouter"]
    small = model.Provider(**{**vars(provider), "chunk_words": words})
    return mock.patch.dict(model.PROVIDERS, openrouter=small)


def run_nori(*args, **options):
    return subprocess.run([sys.executable, "-m", "nori", *map(str, args)], capture_output=True, text=True, **options)
