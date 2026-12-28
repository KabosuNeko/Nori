"""Tests for repair.py. Every EPUB here is generated; no book content."""
import contextlib
import io
import os
import struct
import tempfile
import unittest
import zipfile
from unittest import mock

import repair

PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 600, 900) + b"\x08\x02\0\0\0"
CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')


def page(body, title="Trang", doctype="<!DOCTYPE html>"):
    return (f'<?xml version="1.0" encoding="utf-8"?>\n{doctype}\n<html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head><title>{title}</title></head><body>{body}</body></html>")


def make_epub(path, docs, *, version="3.0", spine_attrs="", guide="", extra=None, mimetype_first=True,
              meta="", spine=None):
    """docs: {file name: xhtml}; spine order is `spine` or the dict order."""
    extra = extra or {}
    items = "".join(f'<item id="d{i}" href="{n}" media-type="application/xhtml+xml"/>' for i, n in enumerate(docs))
    ids = {n: f"d{i}" for i, n in enumerate(docs)}
    refs = "".join(f'<itemref idref="{ids[n]}"/>' for n in (spine or docs))
    opf = (f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="id">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Sách &amp; thử</dc:title>'
           f'<dc:language>vi</dc:language><dc:identifier id="id">x</dc:identifier>{meta}</metadata>'
           f"<manifest>{items}</manifest><spine{spine_attrs}>{refs}</spine>{guide}</package>")
    entries = [("META-INF/container.xml", CONTAINER), ("OEBPS/content.opf", opf)]
    entries += [(f"OEBPS/{n}", d) for n, d in docs.items()] + list(extra.items())
    entries.insert(0 if mimetype_first else 1, ("mimetype", "application/epub+zip"))
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries:
            z.writestr(name, data)


class RepairCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.src = os.path.join(self.dir, "sach.epub")
        self.out = os.path.join(self.dir, "moi.epub")

    def run_cli(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = repair.main([self.src, *argv])
        return code, buf.getvalue()

    def apply(self):
        code, text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 0, text)
        self.assertEqual(repair.inspect_epub(self.out).fixes, {})
        return text

    def read(self, name, path=None):
        with zipfile.ZipFile(path or self.out) as z:
            return z.read(name)

    def assert_no_output(self):
        self.assertEqual(os.listdir(self.dir), ["sach.epub"])


class TestCommandLine(RepairCase):
    def test_report_writes_nothing(self):
        make_epub(self.src, {"a.xhtml": page("<h1>A</h1>", title="")})
        before = open(self.src, "rb").read()
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("title", text)
        self.assertEqual(open(self.src, "rb").read(), before)
        self.assert_no_output()

    def test_apply_says_epubcheck_was_not_run_and_keeps_source(self):
        make_epub(self.src, {"a.xhtml": page("<h1>A</h1>", title="")})
        before = open(self.src, "rb").read()
        self.assertIn("chưa chạy EPUBCheck", self.apply())
        self.assertEqual(open(self.src, "rb").read(), before)

    def test_refuses_source_symlink_existing_and_dangling_out(self):
        make_epub(self.src, {"a.xhtml": page("<h1>A</h1>", title="")})
        before = open(self.src, "rb").read()
        link = os.path.join(self.dir, "link.epub")
        os.symlink(self.src, link)
        dangling = os.path.join(self.dir, "dangling.epub")
        os.symlink(os.path.join(self.dir, "khong-co.epub"), dangling)
        other = os.path.join(self.dir, "co-san.epub")
        open(other, "wb").write(b"giu nguyen")
        for out in (self.src, link, dangling, other):
            code, _text = self.run_cli("--apply", "--out", out)
            self.assertEqual(code, 1, out)
        self.assertEqual(open(self.src, "rb").read(), before)
        self.assertEqual(open(other, "rb").read(), b"giu nguyen")

    def test_apply_and_out_go_together(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")})
        for argv in (["--apply"], ["--out", self.out]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                repair.main([self.src, *argv])
        self.assert_no_output()

    def test_clean_book_has_no_fix_and_writes_nothing(self):
        make_epub(self.src, {"a.xhtml": page("<h1>A</h1><p>Một câu.</p>")})
        self.assertEqual(repair.inspect_epub(self.src).fixes, {})
        code, text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertIn("không ghi file", text)
        self.assert_no_output()

    def test_unreadable_file_is_an_error(self):
        open(self.src, "wb").write(b"khong phai zip")
        code, _text = self.run_cli()
        self.assertEqual(code, 1)


class TestSafety(RepairCase):
    def broken_apply(self, old, new):
        """Apply with a fault injected into the written package."""
        real = repair.te.write_epub

        def faulty(book, out, changed):
            entries = {n: d.replace(old, new) for n, d in book["entries"].items()}
            real({**book, "entries": entries}, out, changed)
        with mock.patch.object(repair.te, "write_epub", faulty):
            code, text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 1, text)
        self.assert_no_output()
        return text

    def test_text_change_is_refused_in_every_extension(self):
        for ext in ("html", "htm", "xhtml"):
            with self.subTest(ext):
                make_epub(self.src, {f"a.{ext}": page("<p>một hai</p>", title="")})
                self.assertIn("chữ", self.broken_apply("một hai".encode(), "một ba".encode()))

    def test_whitespace_change_is_refused(self):
        make_epub(self.src, {"a.html": page("<p>một hai</p>", title="")})
        self.broken_apply("một hai".encode(), "mộthai".encode())

    def test_structure_changes_are_refused(self):
        body = '<p class="a" id="i">x <i>y</i> <a href="#i">z</a></p>'
        for old, new in ((b'class="a"', b'class="b"'), (b'id="i"', b'id="j"'), (b'href="#i"', b'href="#k"'),
                         (b"<i>y</i>", b"y"), (b"<i>y</i>", b"<b>y</b>"), (b"x <i>", b"<i>x "),
                         (b"<body>", b'<body class="q">')):
            with self.subTest(new):
                make_epub(self.src, {"a.xhtml": page(body, title="")})
                self.assertIn("cấu trúc", self.broken_apply(old, new))

    def test_style_attribute_is_not_structure(self):
        a, b = repair.outline(b'<body><p style="color:red">x</p></body>'), repair.outline(b"<body><p>x</p></body>")
        self.assertEqual(a, b)

    def test_missing_head_end_does_not_hide_the_body(self):
        self.assertEqual(repair.outline(b"<html><head><title>t</title><body><p>x</p></body>")[0], "x")

    def test_book_without_text_is_refused(self):
        make_epub(self.src, {"a.xhtml": page('<img src="i.png" alt=""/>', title="")})
        code, text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("không đọc được chữ", text)
        self.assert_no_output()

    def test_spine_order_not_zip_order(self):
        docs = {"b.xhtml": page("<p>hai</p>"), "a.htm": page("<p>một</p>")}
        make_epub(self.src, docs, spine=["a.htm", "b.xhtml"])
        book = repair.te.read_epub(self.src)
        self.assertEqual([t.strip() for t in repair.spine_text(book)], ["một", "hai"])
        swapped = {**book, "spine": book["spine"][::-1]}
        with self.assertRaisesRegex(ValueError, "spine"):
            repair.verify(book, swapped, {})

    def test_image_change_is_refused(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", title="")}, extra={"OEBPS/i.png": PNG})
        self.assertIn("ảnh", self.broken_apply(PNG, PNG + b"\0"))

    def test_duplicate_zip_entries_are_refused(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", title="")})
        with zipfile.ZipFile(self.src, "a") as z, self.assertWarns(UserWarning):
            z.writestr("OEBPS/a.xhtml", page("<p>khác</p>"))
        code, _text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 1)
        self.assert_no_output()

    def test_second_pass_with_changes_is_refused(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", title="")})
        real = repair.inspect_epub

        def never_done(path):
            result = real(path)
            result.fixes["mãi không xong"] = ["x"]
            return result
        with mock.patch.object(repair, "inspect_epub", never_done):
            code, text = self.run_cli("--apply", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("lần hai", text)
        self.assert_no_output()


class TestPackaging(RepairCase):
    def test_mimetype_moves_first_and_is_stored(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, mimetype_first=False)
        self.apply()
        with zipfile.ZipFile(self.out) as z:
            first = z.infolist()[0]
        self.assertEqual((first.filename, first.compress_type, first.extra), ("mimetype", zipfile.ZIP_STORED, b""))

    def test_missing_mimetype_is_added(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")})
        with zipfile.ZipFile(self.src) as z:
            entries = {n: z.read(n) for n in z.namelist() if n != "mimetype"}
        with zipfile.ZipFile(self.src, "w") as z:
            for n, d in entries.items():
                z.writestr(n, d)
        self.apply()
        self.assertEqual(self.read("mimetype"), b"application/epub+zip")

    def test_dotdot_path_is_normalized_and_image_kept(self):
        make_epub(self.src, {"a.xhtml": page('<p>x</p><img src="../Images/i.png" alt=""/>')},
                  extra={"OEBPS/../Images/i.png": PNG})
        self.apply()
        self.assertEqual(self.read("Images/i.png"), PNG)
        self.assertIn(b'src="../Images/i.png"', self.read("OEBPS/a.xhtml"))

    def test_dotdot_twin_is_merged_only_when_identical(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")},
                  extra={"Images/i.png": PNG, "OEBPS/../Images/i.png": PNG})
        self.apply()
        self.assertEqual(self.read("Images/i.png"), PNG)
        os.unlink(self.out)
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")},
                  extra={"Images/i.png": PNG, "OEBPS/../Images/i.png": PNG + b"\0"})
        self.assertEqual(self.run_cli("--apply", "--out", self.out)[0], 1)
        self.assert_no_output()

    def test_path_escaping_the_archive_is_refused(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", title="")}, extra={"../i.png": PNG})
        self.assertEqual(self.run_cli("--apply", "--out", self.out)[0], 1)
        self.assert_no_output()

    def test_empty_title_uses_heading_then_book_title(self):
        svg = "<svg xmlns='http://www.w3.org/2000/svg'><title></title></svg>"
        make_epub(self.src, {"a.xhtml": page("<h2>Một &lt; <i>hai</i></h2>", title="  "),
                             "b.html": page(f"<p>x</p>{svg}", title="").replace("<title></title>", "<title/>", 1),
                             "c.xhtml": page("<p>x</p>", title="Giữ")})
        self.apply()
        self.assertIn("<title>Một &lt; hai</title>", self.read("OEBPS/a.xhtml").decode())
        b = self.read("OEBPS/b.html").decode()
        self.assertIn("<title>Sách &amp; thử</title></head>", b)
        self.assertIn(svg, b)
        self.assertIn("<title>Giữ</title>", self.read("OEBPS/c.xhtml").decode())

    def test_non_utf8_page_is_left_alone_and_reported(self):
        data = page("<p>caf\xe9</p>", title="").replace("utf-8", "iso-8859-1").encode("latin-1")
        make_epub(self.src, {"a.xhtml": data})
        result = repair.inspect_epub(self.src)
        self.assertEqual(result.fixes, {})
        self.assertTrue(any("UTF-8" in k for k in result.notes))

    def test_empty_guide_removed_but_used_guide_kept(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, guide="<guide>\n  </guide>")
        self.apply()
        self.assertNotIn(b"guide", self.read("OEBPS/content.opf"))
        used = '<guide><reference type="toc" href="a.xhtml" title="t"/></guide>'
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, guide=used)
        self.assertEqual(repair.inspect_epub(self.src).fixes, {})

    def test_page_map_attribute_removed(self):
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, spine_attrs=' page-map="pm" toc="ncx"')
        self.apply()
        self.assertIn(b'<spine toc="ncx">', self.read("OEBPS/content.opf"))

    def test_playorder_case_fixed_unless_values_repeat(self):
        ncx = '<ncx><navPoint id="a" playorder="1"/><navPoint id="b" playorder="{}"/><text>playorder="1"</text></ncx>'
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, extra={"OEBPS/toc.ncx": ncx.format(2)})
        self.apply()
        self.assertEqual(self.read("OEBPS/toc.ncx").decode(),
                         ncx.format(2).replace(' playorder="1"/>', ' playOrder="1"/>').replace(
                             ' playorder="2"/>', ' playOrder="2"/>'))
        make_epub(self.src, {"a.xhtml": page("<p>x</p>")}, extra={"OEBPS/toc.ncx": ncx.format(1)})
        result = repair.inspect_epub(self.src)
        self.assertEqual(result.fixes, {})
        self.assertTrue(any("playorder" in k for k in result.notes))

    def test_old_doctype_only_in_epub3_without_named_entities(self):
        old = '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"\n "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">'
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", doctype=old)})
        self.apply()
        self.assertIn(b"<!DOCTYPE html>", self.read("OEBPS/a.xhtml"))
        # Without the DTD &nbsp; is undefined and the page no longer parses.
        make_epub(self.src, {"a.xhtml": page("<p>x&nbsp;y</p>", doctype=old)})
        result = repair.inspect_epub(self.src)
        self.assertEqual(result.fixes, {})
        self.assertTrue(any("DOCTYPE" in k for k in result.notes))
        make_epub(self.src, {"a.xhtml": page("<p>x</p>", doctype=old)}, version="2.0")
        self.assertEqual(repair.inspect_epub(self.src).fixes, {})


class TestReport(RepairCase):
    def notes(self, body, **kw):
        make_epub(self.src, {"a.xhtml": page(body)}, **kw)
        result = repair.inspect_epub(self.src)
        self.assertEqual(result.fixes, {})
        return "\n".join(f"{k}: {v}" for k, v in result.notes.items())

    def test_prose_findings_are_reported_never_fixed(self):
        text = self.notes('<h1>A</h1><p>đi đi về , nhé.</p><p>"Ừ"...</p><p>\xa0</p><p>xong,rồi</p>')
        for part in ("lặp", "trước dấu câu", "ngoặc thẳng", "dấu chấm", "đoạn trống", "sau dấu câu"):
            self.assertIn(part, text)

    def test_clean_prose_has_no_prose_finding(self):
        text = self.notes("<h1>A</h1><p>“Ừ… Được, 3.5 km.” Anh nói. Thư: a@b.com.vn, www.dtv.vn</p>")
        for part in ("lặp", "dấu câu", "ngoặc", "dấu chấm", "đoạn trống", "tiêu đề", "liền nhau"):
            self.assertNotIn(part, text)

    def test_page_without_heading_and_remote_image(self):
        text = self.notes('<p>x</p><img src="https://example.test/i.jpg" alt=""/>')
        self.assertIn("không có tiêu đề", text)
        self.assertIn("ảnh trên mạng", text)

    def test_small_image_and_missing_metadata(self):
        text = self.notes("<h1>A</h1>", extra={"OEBPS/i.png": PNG})
        self.assertIn("600x900", text)
        self.assertIn("tác giả", text)
        self.assertIn("bìa", text)

    def test_jpeg_and_gif_size(self):
        sof = b"\xff\xc0\0\x11\x08" + struct.pack(">HH", 1448, 1072)
        self.assertEqual(repair.image_size(b"\xff\xd8\xff\xe0\0\x04ab" + sof + b"\0" * 12), (1072, 1448))
        self.assertEqual(repair.image_size(b"GIF89a" + struct.pack("<HH", 3, 4)), (3, 4))
        self.assertIsNone(repair.image_size(b"\xff\xd8\xff"))
        self.assertIsNone(repair.image_size(b"rac"))


class TestCompare(RepairCase):
    def compare(self, before, after, before_kw=None, after_kw=None):
        make_epub(self.src, before, **(before_kw or {}))
        make_epub(self.out, after, **(after_kw or {}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = repair.main(["--compare", self.src, self.out])
        return code, buf.getvalue()

    def test_layout_changes_still_match(self):
        before = {"a.html": page('<div class="x">Chương 1</div><p>Một câu.“Hai” <i>ba</i></p><p>bốn</p>')}
        after = {"c1.xhtml": page("<h1>Chương 1</h1>\n<p>Một câu.</p>\n<p>“Hai” <em>ba</em></p>"),
                 "c2.xhtml": page("<p>bốn</p>")}
        code, text = self.compare(before, after)
        self.assertEqual(code, 0, text)
        self.assertIn("KHỚP", text)

    def test_text_differences_show_page_and_both_sides(self):
        before = {"a.htm": page("<p>Câu đầu. Tôi đi học. Câu cuối.</p>")}
        for changed, shown in (("Câu đầu. Tôi về nhà. Câu cuối.", "Tôi về nhà."), ("Câu đầu. Câu cuối.", "Tôi đi học."),
                               ("Câu đầu. Tôi đi học. Thêm. Câu cuối.", "Thêm.")):
            with self.subTest(changed):
                code, text = self.compare(before, {"b.xhtml": page(f"<p>{changed}</p>")})
                self.assertEqual(code, 1)
                self.assertIn("LỆCH", text)
                self.assertIn(shown, text)
                self.assertIn("a.htm", text)

    def test_difference_late_in_a_long_sentence_is_visible(self):
        long = "từ " * 200
        code, text = self.compare({"a.xhtml": page(f"<p>{long}cũ xong.</p>")},
                                  {"a.xhtml": page(f"<p>{long}mới xong.</p>")})
        self.assertEqual(code, 1)
        self.assertIn("cũ xong.", text)
        self.assertIn("mới xong.", text)
        code, text = self.compare({"a.xhtml": page("<p>Web rác Chương một. Hết.</p>")},
                                  {"a.xhtml": page("<p>Chương một. Hết.</p>")})
        self.assertIn("chữ bị mất: 1", text)

    def test_glued_or_split_words_do_not_match(self):
        for a, b in (("một hai", "mộthai"), ("một", "m ột"), ("một</p><p>hai", "mộthai")):
            with self.subTest(b):
                code, text = self.compare({"a.xhtml": page(f"<p>{a}</p>")}, {"a.xhtml": page(f"<p>{b}</p>")})
                self.assertEqual(code, 1)
                self.assertIn("khoảng trắng", text)

    def test_lost_nbsp_does_not_match(self):
        for a, b, expected in (("một\xa0 hai", "một hai", 1), ("một hai", "một\xa0hai", 1), ("một\xa0hai", "một&nbsp; hai", 0),
                               ("một</p><p>\xa0</p><p>hai", "một</p><p>hai", 0)):
            with self.subTest(b=b, a=a):
                code, text = self.compare({"a.xhtml": page(f"<p>{a}</p>")}, {"a.xhtml": page(f"<p>{b}</p>")})
                self.assertEqual(code, expected, text)

    def test_ignore_punctuation_hides_style_but_not_words(self):
        before = 'Anh nói:"Ừ ... đi , nhé\xa0 em." Rồi thôi.'
        make_epub(self.src, {"a.xhtml": page("<p>đó. ... Đó</p>")})
        make_epub(self.out, {"a.xhtml": page("<p>đó. … Đó</p>")})
        self.assertEqual(repair.compare_epubs(self.src, self.out, True), {})
        make_epub(self.src, {"a.xhtml": page(f"<p>{before}</p>")})
        for after, expected in (("Anh nói: “Ừ… đi, nhé em.” Rồi thôi.", 0), ("Anh nói: “Ừ… đi, nhé.” Rồi thôi.", 1),
                                ("Anh nói: “Ừ… đi, nhéem.” Rồi thôi.", 1), ("Anh nói: “Ừ… đi nhé em.” Rồi thôi.", 1)):
            with self.subTest(after):
                make_epub(self.out, {"a.xhtml": page(f"<p>{after}</p>")})
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = repair.main(["--compare", self.src, self.out, "--ignore-punctuation"])
                self.assertEqual(code, expected, buf.getvalue())

    def test_reordered_spine_does_not_match(self):
        docs = {"a.xhtml": page("<p>Một.</p>"), "b.xhtml": page("<p>Hai.</p>")}
        self.assertEqual(self.compare(docs, docs, after_kw={"spine": ["b.xhtml", "a.xhtml"]})[0], 1)

    def test_nav_list_is_not_prose(self):
        nav = {"nav.xhtml": page("<nav><ol><li>Một</li></ol></nav>")}
        docs = {"a.xhtml": page("<p>Một.</p>")}
        self.assertEqual(self.compare(docs, {**nav, **docs})[0], 0)

    def test_no_text_is_an_error_not_a_match(self):
        docs = {"a.html": page("")}
        code, text = self.compare(docs, docs)
        self.assertEqual(code, 1)
        self.assertIn("không đọc được chữ", text)

    def test_images_match_by_content_not_name(self):
        def docs(src):
            return {"a.xhtml": page(f'<p>x</p><img src="{src}" alt=""/>')}
        old = {"extra": {"OEBPS/i.png": PNG, "OEBPS/j.png": PNG}}
        cases = ((docs("k%201.png"), {"OEBPS/k 1.png": PNG}, 0),
                 (docs("k.png"), {"OEBPS/k.png": PNG + b"1"}, 1),
                 ({"a.xhtml": page("<p>x</p>")}, {"OEBPS/i.png": PNG}, 1),
                 (docs("i.png"), {"OEBPS/i.png": PNG, "OEBPS/moi.png": PNG + b"1"}, 1))
        for after, extra, expected in cases:
            with self.subTest(extra):
                code, text = self.compare(docs("i.png"), after, old, {"extra": extra})
                self.assertEqual(code, expected, text)

    def test_compare_excludes_the_other_modes(self):
        for argv in ([], ["--compare", "a", "b", "c.epub"], ["--compare", "a", "b", "--apply", "--out", "c"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                repair.main(argv)


if __name__ == "__main__":
    unittest.main()
