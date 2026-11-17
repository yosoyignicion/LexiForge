"""Exportación premium: ficha de estudio → Markdown limpio + EPUB3.

EPUB3 con zipfile stdlib (mimetype STORED primero, OPF, nav, CSS a medida).
Markdown-lite → XHTML: bullets, negritas, títulos. Ideal para el móvil sin
apps propietarias.
"""
from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path

_CSS = """body{font-family:Georgia,serif;line-height:1.55;color:#1a1a1e;
background:#fdfdfc;padding:1.2em 1.5em}
h1{letter-spacing:-.5px;color:#15234d}h2{color:#2b3a67;border-bottom:1px solid #e8e8ef}
li{margin:.35em 0}code{font-family:ui-monospace,monospace}
blockquote{border-left:3px solid #2b3a67;margin:0;padding-left:1em;color:#444}
"""


def _esc(s: str) -> str:
    return html.escape(s, quote=False)


def md_to_xhtml(md: str) -> str:
    """Conversor markdown-lite a XHTML: h*, bullets, citas, bold/italic, código."""
    out: list[str] = []
    in_ul = False
    for raw in md.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            out.append("</ul>" if in_ul else "")
            in_ul = in_ul and bool(line.strip())
            continue
        x = _esc(line)
        x = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", x)
        x = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", x)
        x = re.sub(r"`([^`]+)`", r"<code>\1</code>", x)
        if m := re.match(r"^(#{1,4})\s+(.*)$", x):
            out.append(f"{'</ul>' if in_ul else ''}<h{len(m.group(1))}>{m.group(2)}</h{len(m.group(1))}>")
            in_ul = False
            continue
        if line.startswith("> ") or line.startswith(">"):
            out.append(f"{'</ul>' if in_ul else ''}<blockquote>{x.lstrip('> ')}</blockquote>")
            in_ul = False
            continue
        if re.match(r"^\s*[-*·]\s+", line):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            li_text = re.sub(r"^\s*[-*·]\s+", "", x)
            out.append(f"<li>{li_text}</li>")
            continue
        if in_ul and not re.match(r"^\s*[-*·]\s+", line):
            out.append("</ul>")
            in_ul = False
        out.append(f"<p>{x}</p>")
    out.append("</ul>" if in_ul else "")
    body = "\n".join(x for x in out if x)
    return f'<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><head><meta charset="utf-8"/><title>ficha</title></head><body>\n{body}\n</body></html>'


def build_epub(title: str, chapters: list[tuple[str, str]], out_path: str | Path,
               author: str = "LexiForge") -> Path:
    """Escribe un EPUB3 válido. chapters = [(título, markdown)].

    mimetype SIEMPRE primero y sin compresión (spec OCF: los lectores lo piden así).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    uid = f"lexiforge-{_esc(re.sub(r'[^a-z0-9]+', '-', title.lower()))}"
    with zipfile.ZipFile(out_path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        files = {"OEBPS/style.css": _CSS}
        sep = "\n"
        for i, (chap_title, md) in enumerate(chapters, start=1):
            xhtml = md_to_xhtml(md).replace("<title>ficha</title>",
                                            f"<title>{_esc(chap_title)}</title>")
            files[f"OEBPS/cap{i:03d}.xhtml"] = xhtml
        manifest_items = sep.join(
            f'    <item id="c{i}" href="cap{i:03d}.xhtml" media-type="application/xhtml+xml"/>'
            for i in range(1, len(chapters) + 1))
        z.writestr("OEBPS/content.opf",
                   f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">urn:uuid:{uid}</dc:identifier>
    <dc:title>{_esc(title)}</dc:title>
    <dc:creator>{_esc(author)}</dc:creator>
    <dc:language>es</dc:language>
    <meta property="dcterms:modified">{out_path.stat().st_mtime:.0f}</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="css" href="style.css" media-type="text/css"/>
{manifest_items}
  </manifest>
  <spine>{''.join(f'<itemref idref="c{i}"/>' for i in range(1, len(chapters) + 1))}</spine>
</package>""")
        nav_items = "\n".join(
            f'    <li><a href="cap{i:03d}.xhtml">{_esc(t)}</a></li>'
            for i, (t, _md) in enumerate(chapters, start=1))
        z.writestr("OEBPS/nav.xhtml",
                   f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>índice</title></head><body>
<nav epub:type="toc"><h1>{_esc(title)}</h1><ol>
{nav_items}
</ol></nav></body></html>""")
        for name, content in files.items():
            z.writestr(name, content)
    return out_path


def export_ficha(md: str, title: str, out_dir: str | Path = "outputs") -> tuple[Path, Path]:
    """Ficha premium → .md + .epub. Devuelve rutas para CLI/GUI."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", title.lower())[:60]
    md_path = d / f"ficha-{safe}.md"
    md_path.write_text(md, encoding="utf-8")
    epub = build_epub(title, [(title, md)], d / f"ficha-{safe}.epub")
    return md_path, epub
