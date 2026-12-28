"""Chapter HTML to tokens and back."""
import unittest

from bs4 import BeautifulSoup
from helpers import BookCase, FakeModel, page

from nori import markup
from nori.translate import translate_source


class TestInlineStyles(unittest.TestCase):
    """Italics written as <span style> must reach the model as a token."""

    def run_on(self, body):
        book = {"entries": {"a.html": f"<html><body>{body}</body></html>".encode()}, "spine": ["a.html"]}
        changed = markup.normalize_inline_styles(book)
        return changed, book["entries"]["a.html"].decode()

    def test_italic_and_bold_spans_become_tags(self):
        changed, out = self.run_on(
            '<p><span style=" font-size: 1em;">I paid for </span><span style=" font-style: italic; font-size: 1em;">it'
            '</span><span style="font-size: 1em;">.</span></p><p><span style="font-weight: 700">Hi <span style="font-style:'
            'oblique">you</span></span></p>')
        self.assertEqual(changed, 1)
        self.assertIn("<p>I paid for <i>it</i>.</p><p><b>Hi <i>you</i></b></p>", out)

    def test_drop_cap_joins_its_word_and_meaningful_spans_stay(self):
        _, out = self.run_on('<p><span style="font-weight: bold; font-size: 2.4em">L</span><span style="font-size: .8em">'
                             'IFE</span> <span class="x" style="font-style: italic">a</span></p>')
        self.assertIn('<p>LIFE <span class="x"><i>a</i></span></p>', out)

    def test_page_without_inline_styles_is_untouched(self):
        body = '<p><span class="x">a</span> <i>b</i><br/></p>'
        changed, out = self.run_on(body)
        self.assertEqual((changed, out), (0, f"<html><body>{body}</body></html>"))

    def test_italic_survives_translation(self):
        _, out = self.run_on('<p><span style="font-style: italic">Why?</span></p>')
        p = BeautifulSoup(out, "html.parser").p
        table = {}
        text, _ok = markup.protect_inline(p.decode_contents(), table)
        self.assertEqual(text, "[[i]]Why?[[/i]]")
        markup.rewrite_block(p, text.replace("Why?", "Sao?"), table)
        self.assertEqual(str(p), "<p><i>Sao?</i></p>")


class TestInlineProtect(unittest.TestCase):
    def test_roundtrip(self):
        inner = "Hello <i>world</i>, <b>bold</b> end."
        text, okp = markup.protect_inline(inner)
        self.assertTrue(okp)
        self.assertIn("[[i]]world[[/i]]", text)
        self.assertIn("[[b]]bold[[/b]]", text)
        restored, okr = markup.restore_sentinels(text)
        self.assertTrue(okr)
        self.assertIn("<i>world</i>", restored)
        self.assertIn("<b>bold</b>", restored)

    def test_source_has_brackets_escapes_but_keeps_tags(self):
        soup = BeautifulSoup("<p>weird [[b> and ]] <i>x</i><br/></p>", "html.parser")
        block = soup.find("p")
        table = {}
        text, okp = markup.protect_inline("".join(str(c) for c in block.contents), table)
        self.assertFalse(okp)
        self.assertIn("[[i]]x[[/i]]", text)
        self.assertIn("[[#0 br]]", text)
        markup.rewrite_block(block, text, table)
        self.assertIn("[[b> and ]]", block.get_text(" ", strip=True))
        self.assertIsNotNone(block.find("i"))
        self.assertIsNotNone(block.find("br"))

    def test_attribute_brackets_and_quotes_roundtrip(self):
        src = '<a href="chap.xhtml" title="A [note] &quot;q&quot;">link</a>'
        text, _okp = markup.protect_inline(src)
        self.assertNotIn("[note]", text)
        html, okr = markup.restore_sentinels(text)
        self.assertTrue(okr)
        node = markup.sanitize_inner(html)[0]
        self.assertEqual(node.get("href"), "chap.xhtml")
        self.assertEqual(node.get("title"), 'A [note] "q"')

    def test_unbalanced_falls_back(self):
        restored, ok = markup.restore_sentinels("[[i]]only open")
        self.assertFalse(ok)


class TestChunking(unittest.TestCase):
    def test_chunks_respect_max_size(self):
        raw = ["x" * 400, "y" * 500, "z" * 400]
        soup = BeautifulSoup("<p>" + "</p><p>".join(raw) + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        chunks = markup.build_chunks(blocks, 800)
        self.assertEqual(len(chunks), 3)
        for c in chunks:
            self.assertLessEqual(sum(len(b.get_text(" ", strip=False)) for b in c), 800)

    def test_chunks_respect_max_words(self):
        soup = BeautifulSoup(
            "<p>" + "word " * 1000 + "</p><p>" + "word " * 1000 + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        chunks = markup.build_chunks(blocks, 10 ** 6, 1500)
        self.assertEqual(len(chunks), 2)

    def testcount_words_cjk(self):
        self.assertEqual(markup.count_words("hello world"), 2)
        self.assertEqual(markup.count_words("第一章"), 3)  # 3 CJK chars, no space
        self.assertEqual(markup.count_words("第一章 朝"), 4)  # 4 CJK chars

    def test_unbroken_token_respects_max_chars(self):
        soup = BeautifulSoup("<p>" + "漢" * 2000 + "</p>", "html.parser")
        chunks = markup.build_chunks(list(markup.iter_blocks(soup)), 1000, 0, soup)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c[0].get_text()) <= 1000 for c in chunks))
        self.assertEqual("".join(c[0].get_text() for c in chunks), "漢" * 2000)

    def test_full_chunk_flushes_before_empty_inline_text(self):
        soup = BeautifulSoup("<p>a b c d e<i></i>f</p>", "html.parser")
        chunks = markup.build_chunks(list(markup.iter_blocks(soup)), 10 ** 6, 5, soup)
        words = [markup.count_words(" ".join(b.get_text(" ", strip=False) for b in c))
                 for c in chunks]
        self.assertTrue(all(w <= 5 for w in words), words)
        self.assertEqual(sum(words), 6)

    def test_single_block_over_limit_is_split(self):
        """One oversized paragraph must be split into <=max_words parts, never
        sent whole (a 7000-word <p> used to become a single 7000-word chunk)."""
        soup = BeautifulSoup("<p>" + "word " * 7000 + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        chunks = markup.build_chunks(blocks, 10 ** 6, 2500, soup)
        words = [sum(markup.count_words(b.get_text(" ", strip=False)) for b in c)
                 for c in chunks]
        self.assertEqual(len(chunks), 3)
        self.assertTrue(all(w <= 2500 for w in words), words)
        # parts are spliced into the soup so translated content survives
        self.assertEqual(len(soup.find_all("p")), 3)

    def test_oversized_block_after_a_short_one_is_split(self):
        """An open chunk must not let the next oversized paragraph through whole."""
        long_text = " ".join(f"Line {i} ends here." for i in range(100))
        html = (f'<body><p id="a">First words.</p><p id="b">{long_text}</p>'
                '<p id="c">Last words.</p></body>')

        def norm(text):
            return " ".join(text.split())

        for size, words in ((300, 0), (10 ** 6, 50)):
            with self.subTest(chunk_size=size, chunk_words=words):
                soup = BeautifulSoup(html, "html.parser")
                texts = [" ".join(b.get_text(" ", strip=False) for b in c) for c in
                         markup.build_chunks(list(markup.iter_blocks(soup)), size, words, soup)]
                self.assertLessEqual(max(map(len, texts)), size)
                if words:
                    self.assertLessEqual(max(map(markup.count_words, texts)), words)
                self.assertEqual(norm(" ".join(texts)), f"First words. {long_text} Last words.")

    def test_oversized_inline_wrapper_is_split(self):
        """A 3000-word <i> letter must not become one oversized request, and
        the parts keep the italic formatting."""
        soup = BeautifulSoup("<p><i>" + "word " * 3000 + "</i></p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        chunks = markup.build_chunks(blocks, 10 ** 6, 2500, soup)
        words = [sum(markup.count_words(b.get_text(" ", strip=False)) for b in c)
                 for c in chunks]
        self.assertEqual(len(chunks), 2)
        self.assertTrue(all(w <= 2500 for w in words), words)
        self.assertTrue(all(b.find("i") is not None for c in chunks for b in c))

    def test_split_never_tears_sentences(self):
        """Splitting cuts at sentence boundaries: no sentence may be split
        across two requests (that would lose the model's context)."""
        sent = ("a " * 49 + "Stop. ") * 60  # 60 sentences x 50 words = 3000
        soup = BeautifulSoup("<p>" + sent + "</p>", "html.parser")
        chunks = markup.build_chunks(list(markup.iter_blocks(soup)), 16000, 2500, soup)
        texts = [" ".join(b.get_text(" ", strip=False) for b in c).rstrip()
                 for c in chunks]
        self.assertEqual(len(chunks), 2)
        for t in texts:
            self.assertTrue(t.endswith("Stop."), t[-30:])
            self.assertEqual(t.count("Stop.") * 50, len(t.split()))


class TestDivFallbackBlocks(unittest.TestCase):
    def test_text_only_leaf_divs_yield(self):
        html = ("<div><p>Para</p></div>"
                "<div>Bare paragraph</div>"
                "<div><div>Nested bare</div></div>")
        blocks = list(markup.iter_blocks(BeautifulSoup(html, "html.parser")))
        got = [(b.name, b.get_text(" ", strip=True)) for b in blocks]
        self.assertEqual(got, [
            ("p", "Para"),
            ("div", "Bare paragraph"),
            ("div", "Nested bare"),
        ])

    def test_container_never_double_yields(self):
        soup = BeautifulSoup("<div><p>Only para</p></div>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].name, "p")

    def test_bare_text_next_to_nested_blocks_is_wrapped(self):
        """Text sitting directly in body/div next to nested blocks used to be
        skipped entirely (never translated)."""
        for html, expected in [
            ("<body>Hello <i>there</i><p>Para</p></body>", ["Hello there", "Para"]),
            ("<div>Intro<div>Nested</div></div>", ["Intro", "Nested"]),
            ("<body>Only text</body>", ["Only text"]),
        ]:
            soup = BeautifulSoup(html, "html.parser")
            got = [b.get_text(" ", strip=True) for b in markup.iter_blocks(soup)]
            self.assertEqual(got, expected, html)

    def test_pre_is_a_block(self):
        soup = BeautifulSoup("<pre>code line</pre>", "html.parser")
        self.assertEqual([b.name for b in markup.iter_blocks(soup)], ["pre"])


class TestNestedBlockDedup(unittest.TestCase):
    def test_wrapper_with_nested_blocks_yields_inner_only(self):
        """<blockquote><p>x</p></blockquote> must send x once (the inner p), not
        twice (wrapper + inner): a nested paragraph used to be paid for twice."""
        soup = BeautifulSoup(
            "<blockquote><p>One.</p><p>Two.</p></blockquote>"
            "<ul><li><p>Three.</p></li></ul>", "html.parser")
        got = [(b.name, b.get_text(" ", strip=True)) for b in markup.iter_blocks(soup)]
        self.assertEqual(got, [("p", "One."), ("p", "Two."), ("p", "Three.")])

    def test_wrapper_with_own_text_wins_over_nested(self):
        """A wrapper that carries its own text is the block to translate, and
        its nested blocks are skipped so nothing is sent twice."""
        soup = BeautifulSoup("<li>Label <p>detail</p></li>", "html.parser")
        got = [(b.name, b.get_text(" ", strip=True)) for b in markup.iter_blocks(soup)]
        self.assertEqual(got, [("li", "Label detail")])

    def test_nested_tag_survives_the_rewrite(self):
        """The inner p must still exist after the in-place rewrite, otherwise
        paragraph breaks inside a blockquote get flattened."""
        soup = BeautifulSoup("<blockquote><p>One.</p><p>Two.</p></blockquote>",
                             "html.parser")
        for block in markup.iter_blocks(soup):
            for child in list(block.contents):
                child.extract()
            block.append("translated")
        self.assertEqual(len(soup.find("blockquote").find_all("p")), 2)

    def test_inline_label_beside_nested_blocks_is_yielded(self):
        soup = BeautifulSoup(
            '<ol><li><a href="p1">Part 1</a><ol><li><a href="c1">Ch 1</a></li></ol></li>'
            "<li><b>Note</b><p>desc</p></li><li><a href='i'><img src='i'/></a><p>x</p></li></ol>",
            "html.parser")
        self.assertEqual([b.get_text() for b in markup.iter_blocks(soup)],
                         ["Part 1", "Ch 1", "Note", "desc", "x"])


class TestInlineNesting(unittest.TestCase):
    def test_ruby_nesting_roundtrip(self):
        src = '<ruby>確<rt>たし</rt></ruby>です'
        text, okp = markup.protect_inline(src)
        self.assertTrue(okp)
        self.assertIn("[[ruby]]", text)
        self.assertIn("[[rt]]たし[[/rt]]", text)
        html, okr = markup.restore_sentinels(text)
        self.assertTrue(okr)
        self.assertIn("<ruby>", html)

    def test_anchor_keeps_href(self):
        src = '<a href="chap1.xhtml" id="c1">Chapter One</a>'
        text, okp = markup.protect_inline(src)
        self.assertTrue(okp)
        self.assertIn('[[a href="chap1.xhtml" id="c1"]]Chapter One[[/a]]', text)
        html, ok = markup.restore_sentinels(text)
        self.assertTrue(ok)
        node = markup.sanitize_inner(html)[0]
        self.assertEqual(node.get("href"), "chap1.xhtml")
        self.assertEqual(node.get("id"), "c1")

    def test_span_class_whitelist(self):
        src = '<span class="red" data-x="1">hi</span>'
        text, okp = markup.protect_inline(src)
        self.assertTrue(okp)
        html, _ = markup.restore_sentinels(text)
        node = markup.sanitize_inner(html)[0]
        self.assertEqual(node.get("class"), ["red"])
        self.assertIsNone(node.get("data-x"))


class TestOpaquePlaceholders(unittest.TestCase):
    """Atomic elements (img/br/svg/...) are sent to the model as [[#N tag]] and
    put back as the ORIGINAL node: the model can neither delete them nor
    rewrite a src/path, and attributes it never saw survive untouched."""

    def _rewrite(self, inner_html, translated):
        soup = BeautifulSoup(f"<p>{inner_html}</p>", "html.parser")
        block = soup.find("p")
        table = {}
        text, ok = markup.protect_inline("".join(str(c) for c in block.contents), table)
        self.assertTrue(ok)
        markup.rewrite_block(block, translated, table)
        return text, block

    def test_atomic_tags_become_placeholders(self):
        text, _ = self._rewrite('Line one<br/>Line two <img src="ill1.jpg" alt="art"/>', "x")
        self.assertEqual(text, 'Line one[[#0 br]]Line two [[#1 img]]')

    def test_original_node_restored_verbatim(self):
        _text, block = self._rewrite('<img src="ill1.jpg" alt="art" data-x="1"/>', "[VI] [[#0 img]]")
        img = block.find("img")
        self.assertEqual(img["src"], "ill1.jpg")
        self.assertEqual(img["alt"], "art")
        self.assertEqual(img["data-x"], "1")     # not dropped by sanitizing

    def test_br_keeps_the_two_lines(self):
        _text, block = self._rewrite("Line one<br/>Line two", "[VI] Line one [[#0 br]] Line two")
        self.assertEqual(len(block.find_all("br")), 1)
        self.assertEqual(block.get_text(" ", strip=True), "[VI] Line one Line two")

    def test_dropped_placeholder_is_kept_at_block_end(self):
        _text, block = self._rewrite('a<img src="i.png"/>b', "[VI] ab")
        self.assertEqual(block.find("img")["src"], "i.png")
        self.assertEqual(block.get_text(strip=True), "[VI] ab")

    def test_doubled_placeholder_yields_two_nodes(self):
        _text, block = self._rewrite('<img src="i.png"/>', "[[#0 img]] and [[#0 img]]")
        self.assertEqual(len(block.find_all("img")), 2)

    def test_inline_token_across_a_placeholder_survives(self):
        """<i>a <img/> b</i> must stay italic, with the image still inside."""
        _text, block = self._rewrite('<i>a <img src="i.png"/> b</i>',
                                     "[[i]][VI] a [[#0 img]] b[[/i]]")
        italic = block.find("i")
        self.assertIsNotNone(italic)
        self.assertEqual(len(italic.find_all("img")), 1)

    def test_placeholder_keeps_its_place_before_inline_siblings(self):
        inner = 'A<br/>B <i>c</i> D<img src="i.png"/><b>e</b>'
        for translated in ("A[[#0 br]]B [[i]]c[[/i]] D[[#1 img]][[b]]e[[/b]]",
                           "[[b]]x[[#0 br]]y [[i]]z[[/i]] w[[/b]] [[#1 img]]"):
            _text, block = self._rewrite(inner, translated)
            self.assertEqual(markup.protect_inline(block.decode_contents())[0], translated)

    def test_svg_keeps_its_geometry(self):
        _text, block = self._rewrite('<svg viewBox="0 0 10 10"><circle r="4"/></svg>',
                                     "[[#0 svg]]")
        svg = block.find("svg")
        self.assertEqual(svg["viewbox"], "0 0 10 10")
        self.assertEqual(len(svg.find_all("circle")), 1)

    def test_source_with_brackets_keeps_the_placeholder(self):
        soup = BeautifulSoup("<p>a <br/> b [[x]]</p>", "html.parser")
        block = soup.find("p")
        text, ok = markup.protect_inline("".join(str(c) for c in block.contents), {})
        self.assertFalse(ok)
        self.assertIn("[[#0 br]]", text)
        self.assertNotIn("[[x]]", text)


class TestBlockTagCoverage(unittest.TestCase):
    def test_table_and_details_text_is_translated(self):
        """th/caption/summary carry real text (LN stat screens); if they are not
        blocks, that text is never sent and stays in the source language."""
        soup = BeautifulSoup(
            "<table><caption>Stats</caption><tr><th>Name</th><td>1</td></tr></table>"
            "<details><summary>More</summary><p>Body</p></details>", "html.parser")
        got = [b.get_text(" ", strip=True) for b in markup.iter_blocks(soup)]
        self.assertEqual(got, ["Stats", "Name", "1", "More", "Body"])


class TestStripFurigana(unittest.TestCase):
    def test_strip_furigana_html(self):
        html = '<p><ruby>漢字<rt>かんじ</rt><rp>(</rp></ruby>と<ruby>文<rt>ふみ</rt></ruby>字</p>'
        soup = BeautifulSoup(html, "html.parser")
        markup.strip_furigana(soup)
        self.assertNotIn("かんじ", str(soup))
        self.assertNotIn("ふみ", str(soup))
        self.assertIn("漢字と文字", soup.get_text())


class TestSceneBreaks(unittest.TestCase):
    def test_a_chunk_ends_at_a_scene_break(self):
        for divider, first in (("<hr/>", 1), ("<p>* * *</p>", 2)):
            soup = BeautifulSoup(f"<p>{'word ' * 20}</p>{divider}<p>{'other ' * 20}</p>", "html.parser")
            chunks = markup.build_chunks(list(markup.iter_blocks(soup)), 10 ** 6, 0, soup)
            self.assertEqual([len(chunk) for chunk in chunks], [first, 1])
            self.assertIn("other", chunks[1][0].get_text())


class TestMarkupSurvives(BookCase):
    def translate(self, body):
        job = self.job(page(body))
        with FakeModel().active():
            html = translate_source(job, "c1")
        return markup.restore_svg_case(html, job.source("c1"))

    def test_link_targets_and_note_links_survive(self):
        out = self.translate('<p>One<sup id="n1">1</sup> <span id="m">two</span> '
                             '<a epub:type="noteref" href="#n1">3</a></p>')
        for kept in ('<sup id="n1">', '<span id="m">', 'epub:type="noteref"'):
            self.assertIn(kept, out)

    def test_link_targets_on_tags_that_are_dropped_survive(self):
        out = self.translate('<ul><li>Label <p id="p1">one</p></li></ul><p><font id="f1">two</font> <a name="n">x</a></p>')
        for kept in ('id="p1"', 'id="f1"', 'name="n"'):
            self.assertIn(kept, out)

    def test_divs_in_a_wrapper_stay_separate_paragraphs(self):
        for wrapper in ("blockquote", "li", "td"):
            out = self.translate(f"<{wrapper}><div>First.</div><div>Second.</div></{wrapper}>")
            self.assertIn("<div>[VI] First.</div><div>[VI] Second.</div>", out, wrapper)

    def test_quote_and_small_text_tags_survive(self):
        body = "<p>A <q>b</q> <small>c</small> <s>d</s> <cite>e</cite></p>"
        self.assertIn(body.replace("A ", "[VI] A ", 1), self.translate(body))

    def test_svg_keeps_its_case(self):
        svg = '<svg viewBox="0 0 9 9"><linearGradient id="g"></linearGradient><text>Hello World</text></svg>'
        out = self.translate(f"<div>{svg}</div><p>viewbox World</p>")
        for kept in ('viewBox="0 0 9 9"', "<linearGradient", "</linearGradient>", "viewbox World"):
            self.assertIn(kept, out)

    def test_blocks_are_sent_in_reading_order(self):
        soup = BeautifulSoup("<body><div>1</div><p>2</p><div>3</div></body>", "html.parser")
        self.assertEqual([b.get_text() for b in markup.iter_blocks(soup)], ["1", "2", "3"])


if __name__ == "__main__":
    unittest.main()
