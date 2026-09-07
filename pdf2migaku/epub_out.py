"""Milestone I: EPUB 3 export (textbook-like navigation).

No third-party deps: EPUB is a zip with a known layout. Pages become chapters
with a navigable TOC; images ride along; the original-page images stay in
collapsed <details> blocks.
"""

from __future__ import annotations

import datetime
import hashlib
import re
import zipfile
from pathlib import Path

from .html_out import CSS, esc, page_html
from .models import Document

MIMETYPE = "application/epub+zip"

# make void elements self-closing so chapters are valid XHTML
_VOID_RE = re.compile(r"<(img|br|hr|meta|link|input)([^>]*?)>", re.I)


def to_xhtml(s: str) -> str:
    def fix(m: re.Match) -> str:
        if m.group(0).endswith("/>"):
            return m.group(0)
        return f"<{m.group(1)}{m.group(2)} />"

    return _VOID_RE.sub(fix, s)

XHTML_PAGE = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}">
<head>
<title>{title}</title>
<link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
{body}
</body>
</html>
"""

NAV_PAGE = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body>
<nav epub:type="toc"><h1>Contents</h1><ol>
{items}
</ol></nav>
</body>
</html>
"""

CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""

IMAGE_MEDIA = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}


def _page_title(p, idx: int) -> str:
    for b in p.blocks:
        if b.type.value in ("title",) and b.text:
            return b.text
    for b in p.blocks:
        if b.type.value == "section" and (b.heading or b.text):
            return b.heading or b.text or f"Page {idx + 1}"
    return f"Page {idx + 1}"


def _ncx(doc: Document, uid: str, titles: list[tuple[str, str]]) -> str:
    pts = "".join(
        f'<mapPoint id="p{i}" playOrder="{i + 1}"><mapLabel><label>{esc(t)}</label></mapLabel>'
        f'<content src="{href}"/></mapPoint>'
        for i, (t, href) in enumerate(titles)
    )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head><meta name="dtb:uid" content="{uid}"/><meta name="dtb:depth" content="1"/></head>
<docTitle><text>{esc(doc.title)}</text></docTitle>
<navMap>{pts}</navMap>
</ncx>
"""


def _opf(doc: Document, uid: str, modified: str, titles: list[tuple[str, str]],
         assets: list[str]) -> str:
    meta = f'<dc:date>{modified}</dc:date>'
    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    spine = []
    for i, (_, href) in enumerate(titles):
        manifest_items.append(
            f'<item id="page{i}" href="{href}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="page{i}"/>')
    for a in assets:
        ext = Path(a).suffix.lower()
        iid = "a" + hashlib.md5(a.encode()).hexdigest()[:10]
        manifest_items.append(
            f'<item id="{iid}" href="{a}" media-type="{IMAGE_MEDIA.get(ext, "application/octet-stream")}"/>'
        )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" xml:lang="{doc.language}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">{uid}</dc:identifier>
<dc:title>{esc(doc.title)}</dc:title>
<dc:language>{doc.language}</dc:language>
<dc:creator>pdf2migaku</dc:creator>
{meta}
<meta property="dcterms:modified">{modified}</meta>
</metadata>
<manifest>{''.join(manifest_items)}</manifest>
<spine toc="ncx">{''.join(spine)}</spine>
</package>
"""


def write_epub(
    doc: Document,
    out_path: Path,
    base_dir: Path,
    include_page_images: bool = False,
    page_png_refs: dict[int, str] | None = None,
) -> Path:
    out_path = Path(out_path)
    base_dir = Path(base_dir)
    page_png_refs = page_png_refs or {}

    bodies, titles = [], []
    for i, p in enumerate(doc.pages):
        inner = page_html(p, include_page_images, page_png_refs.get(p.page))
        title = _page_title(p, i)[:90]
        bodies.append(to_xhtml(inner))
        titles.append((title, f"page{i + 1}.xhtml"))

    all_html = "\n".join(bodies)
    assets = sorted(set(re.findall(r'src="(assets/[^"]+)"', all_html)))

    uid = "urn:uuid:" + hashlib.md5(str(doc.source).encode()).hexdigest()
    modified = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    with zipfile.ZipFile(out_path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", _opf(doc, uid, modified, titles, assets))
        z.writestr("OEBPS/toc.ncx", _ncx(doc, uid, titles))
        z.writestr(
            "OEBPS/nav.xhtml",
            NAV_PAGE.format(
                items="\n".join(
                    f'<li><a href="{href}">{esc(t)}</a></li>' for t, href in titles
                )
            ),
        )
        z.writestr("OEBPS/style.css", CSS)
        for i, body in enumerate(bodies):
            z.writestr(
                f"OEBPS/page{i + 1}.xhtml",
                XHTML_PAGE.format(
                    lang=doc.language,
                    title=esc(titles[i][0]),
                    body=body,
                ),
            )
        for a in assets:
            src = base_dir / a
            if src.exists():
                z.write(src, f"OEBPS/{a}")
    return out_path
