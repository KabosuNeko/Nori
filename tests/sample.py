"""A small valid EPUB 3 for tests and CI: python tests/sample.py en|ja|zh out.epub"""

import sys
import zipfile


def make_sample(out_path: str, lang_code: str) -> None:
    if lang_code == "ja":
        chapters = [
            ("第一章", "朝、私は目が覚めた。窓の外には<b>雪</b>が降っていた。それがすべての始まりだった。"),
            ("第二章", "彼女は<i>静かに</i>微笑んだ。「また明日ね」とささやいた。"),
        ]
    elif lang_code == "zh":
        chapters = [
            ("第一章", "清晨，我睁开了眼睛。窗外正下着<b>雪</b>。这就是一切的开端。"),
            ("第二章", "她<i>静静地</i>微笑着，低声说道：“明天见。”"),
        ]
    else:
        chapters = [
            (
                "Chapter One",
                "It was a dark and stormy night. <i>The wind howled</i> through the pines. "
                'She could only whisper: "Don\'t go."',
            ),
            ("Chapter Two", "He opened the letter with <b>trembling</b> hands and read the first line."),
        ]

    opf = """<?xml version='1.0' encoding='utf-8'?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="id" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Sample Novel</dc:title>
    <dc:language>{lang}</dc:language>
    <dc:identifier id="id">sample-1</dc:identifier>
    <meta property="dcterms:modified">1980-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="css" href="style.css" media-type="text/css"/>
    {manifest}
  </manifest>
  <spine>
    {spine}
  </spine>
</package>"""

    container = """<?xml version='1.0' encoding='utf-8'?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

    def nav_doc() -> str:
        items = "".join(f'<li><a href="chap{i}.xhtml">{title}</a></li>' for i, (title, _text) in enumerate(chapters, 1))
        return (
            "<?xml version='1.0' encoding='utf-8'?><html "
            "xmlns='http://www.w3.org/1999/xhtml' "
            "xmlns:epub='http://www.idpf.org/2007/ops'><head><title>Mục lục</title></head>"
            f'<body><nav epub:type="toc" id="toc"><ol>{items}</ol></nav></body></html>'
        )

    manifest_entries, spine_entries = [], []
    with zipfile.ZipFile(out_path, "w") as z:
        z.writestr(
            zipfile.ZipInfo("mimetype", (1980, 1, 1, 0, 0, 0)), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )
        z.writestr("META-INF/container.xml", container)
        # EPUB 3 requires exactly one manifest item with properties="nav"; it is
        # kept OUT of the spine so the sample also exercises _localize_nav().
        z.writestr("OEBPS/nav.xhtml", nav_doc())
        # A stylesheet in the sample means the CI EPUBCheck run also validates
        # the package the tool writes after appending the reading-layout CSS.
        z.writestr("OEBPS/style.css", "body { margin: 0; }\np { text-indent: 1em; }\n")
        for i, (title, text) in enumerate(chapters, 1):
            fname = f"OEBPS/chap{i}.xhtml"
            body = f"<h1>{title}</h1><p>{text}</p>"
            xhtml = (
                f"<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml'>"
                f"<head><title>{title}</title>"
                f"<link rel='stylesheet' type='text/css' href='style.css'/></head>"
                f"<body>{body}</body></html>"
            )
            z.writestr(fname, xhtml)
            manifest_entries.append(f'<item id="c{i}" href="chap{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine_entries.append(f'<itemref idref="c{i}"/>')
        z.writestr(
            "OEBPS/content.opf",
            opf.format(lang=lang_code, manifest="\n    ".join(manifest_entries), spine="\n    ".join(spine_entries)),
        )


if __name__ == "__main__":
    make_sample(sys.argv[2], sys.argv[1])
