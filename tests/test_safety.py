"""Ways a run used to lose text, overwrite a book, or claim to be done when it was not."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

import translate_epub as te


def make_book(path, pages=None, extra=None):
    """The sample book with some pages replaced; `pages` maps chap1/chap2 to bytes."""
    te.make_sample(path, "en")
    with zipfile.ZipFile(path) as z:
        entries = {i.filename: z.read(i) for i in z.infolist()}
    for name, data in (pages or {}).items():
        entries[f"OEBPS/{name}.xhtml"] = data
    entries.update(extra or {})
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)


def page(body, head="<title>t</title>", declaration="<?xml version='1.0' encoding='utf-8'?>"):
    return f"{declaration}<html xmlns='http://www.w3.org/1999/xhtml'><head>{head}</head><body>{body}</body></html>"


def fake_model(sent=None, qa='{"errors": []}'):
    """Stands in for te.translate: tags every block, answers QA with `qa`."""
    def answer(*args, **kwargs):
        user = kwargs.get("user", args[2] if len(args) > 2 else "")
        if user.startswith("SOURCE:"):
            if sent is not None:
                sent.append("QA")
            return qa
        blocks = json.loads(user)["b"]
        if sent is not None:
            sent.extend(blocks)
        return json.dumps({"t": ["[VI] " + b for b in blocks]})
    return answer


def run_main(*argv, model=None):
    """(exit code, stdout, stderr) of one command line."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(te, "translate", side_effect=model or fake_model()), \
            mock.patch.object(te.time, "sleep"), mock.patch("sys.argv", ["nori", *map(str, argv)]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            te.main()
        except SystemExit as e:
            code = e.code or 0
    return code, out.getvalue(), err.getvalue()


class InTempDir(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def path(self, *parts):
        return os.path.join(self.dir, *parts)


class TestDeclaredEncoding(InTempDir):
    def translate(self, data, model=None):
        folder = tempfile.mkdtemp(dir=self.dir)
        book, out = os.path.join(folder, "a.epub"), os.path.join(folder, "v.epub")
        make_book(book, {"chap1": data})
        result = run_main(book, "--out", out, model=model)
        text = ""
        if os.path.exists(out):
            with zipfile.ZipFile(out) as z:
                text = z.read("OEBPS/chap1.xhtml").decode("utf-8")
        return result, text

    def test_declared_encodings_reach_the_model_and_the_book_intact(self):
        for declared, codec in (("utf-16", "utf-16"), ("gb2312", "gb18030"), ("Shift_JIS", "cp932")):
            with self.subTest(declared):
                source = page("<p>清晨、雪が Snow fell.</p>",
                              declaration=f"<?xml version='1.0' encoding='{declared}'?>").encode(codec)
                sent = []
                (code, _out, _err), text = self.translate(source, fake_model(sent))
                self.assertEqual(code, 0)
                self.assertIn("清晨、雪が Snow fell.", sent)
                self.assertIn("[VI] 清晨、雪が Snow fell.", text)
                self.assertIn("encoding='utf-8'", text)

    def test_charset_in_a_meta_tag_counts_and_is_updated(self):
        source = page("<p>清晨、雪が Snow.</p>", head='<meta charset="gbk"/><title>t</title>', declaration="").encode("gbk")
        (code, _out, _err), text = self.translate(source)
        self.assertEqual(code, 0)
        self.assertIn("清晨、雪が Snow.", text)
        self.assertIn('charset="utf-8"', text)

    def test_uncertain_encoding_stops_before_the_model(self):
        cases = {"no declaration": page("<p>清晨、雪が Snow.</p>", declaration="").encode("gbk"),
                 "wrong declaration": page("<p>清晨、雪が Snow.</p>").encode("gbk"),
                 "bytes are UTF-8 but declared GBK":
                     page("<p>清晨、雪が Snow.</p>", declaration="<?xml version='1.0' encoding='gbk'?>").encode("utf-8"),
                 "unknown codec": page("<p>é</p>", declaration="<?xml version='1.0' encoding='x-none'?>").encode("latin-1")}
        for label, source in cases.items():
            with self.subTest(label):
                sent = []
                (code, _out, err), text = self.translate(source, fake_model(sent))
                self.assertNotEqual(code, 0)
                self.assertIn("OEBPS/chap1.xhtml", err)
                self.assertEqual((sent, text), ([], ""))

    def test_utf8_pages_keep_their_bytes(self):
        data = page("<p>é</p>").encode()
        book = {"entries": {"a.xhtml": data}, "spine": ["a.xhtml"]}
        te.normalize_encoding(book)
        self.assertIs(book["entries"]["a.xhtml"], data)
