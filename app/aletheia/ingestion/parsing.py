"""Turn uploaded bytes into normalized, Markdown-flavoured text.

Every format ends up as plain text where headings are ``#`` lines and paragraphs are separated
by blank lines. The structure-aware chunker relies on those headings; the other chunkers only
need clean text. Offsets stored with each chunk refer to this normalized text.
"""

import csv
import html
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

from bs4 import BeautifulSoup, Tag

# Bump whenever a change alters parser output (text or title) for existing input: documents
# processed by an older version are re-processed on the next ingestion (ADR-0014).
# 2: HTML entities in Markdown front-matter titles are decoded ("Templates &amp; Tools").
PARSER_VERSION = 2


class UnsupportedFormatError(ValueError):
    pass


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    text: str


SUPPORTED_EXTENSIONS = {".md", ".markdown", ".txt", ".html", ".htm", ".csv", ".pdf", ".docx"}

MIME_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".csv": "text/csv",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def mime_type_for(filename: str) -> str:
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in MIME_TYPES:
        raise UnsupportedFormatError(f"unsupported file type: {ext or '(none)'}")
    return MIME_TYPES[ext]


def parse(data: bytes, *, filename: str) -> ParsedDocument:
    ext = PurePosixPath(filename).suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise UnsupportedFormatError(f"unsupported file type: {ext or '(none)'}")
    stem = PurePosixPath(filename).stem
    try:
        title, text = parser(data, stem)
    except (UnsupportedFormatError, ParseError):
        raise
    except Exception as exc:  # third-party parsers raise anything on malformed input
        raise ParseError(f"could not parse {ext} file: {type(exc).__name__}") from exc
    text = _tidy(text)
    if not text:
        raise ParseError("document has no extractable text")
    return ParsedDocument(title=title.strip() or stem, text=text)


# ---------------------------------------------------------------- helpers


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _first_heading(text: str) -> str | None:
    match = re.search(r"^#\s+(.+?)\s*#*\s*$", text, re.M)
    return match.group(1) if match else None


# ---------------------------------------------------------------- markdown

_FRONT_MATTER = re.compile(r"\A(?:---\n(?P<yaml>.*?)\n---|\+\+\+\n(?P<toml>.*?)\n\+\+\+)\n", re.S)
_FM_TITLE = re.compile(r"""^title\s*[:=]\s*["']?(?P<title>.+?)["']?\s*$""", re.M)
_SHORTCODE = re.compile(r"\{\{[<%].*?[%>]\}\}", re.S)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^()]|\([^)]*\))*\)")
_HTML_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9-]*(?:\s[^<>]*)?/?>")


def _parse_markdown(data: bytes, stem: str) -> tuple[str, str]:
    text = _decode(data).replace("\r\n", "\n")
    title: str | None = None
    if match := _FRONT_MATTER.match(text):
        front = match.group("yaml") or match.group("toml") or ""
        if fm_title := _FM_TITLE.search(front):
            title = html.unescape(fm_title.group("title"))
        text = text[match.end() :]
    text = _HTML_COMMENT.sub("", text)
    text = _SHORTCODE.sub("", text)  # Hugo shortcodes: drop the tags, keep wrapped content
    text = _IMAGE.sub("", text)
    text = _LINK.sub(r"\1", text)  # keep link text, drop the URL
    text = _HTML_TAG.sub("", text)
    return title or _first_heading(text) or stem, text


def _parse_text(data: bytes, stem: str) -> tuple[str, str]:
    return stem, _decode(data)


# ---------------------------------------------------------------- html

_BLOCK_TAGS = {"p", "div", "section", "article", "blockquote", "pre", "table", "tr"}


def _parse_html(data: bytes, stem: str) -> tuple[str, str]:
    soup = BeautifulSoup(data, "lxml")
    for tag in soup(["script", "style", "noscript", "template", "nav", "footer"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else None
    body = soup.body or soup
    lines: list[str] = []
    for el in body.find_all(True):
        if not isinstance(el, Tag):
            continue
        name = el.name or ""
        if re.fullmatch(r"h[1-6]", name):
            lines.append(f"\n{'#' * int(name[1])} {el.get_text(' ', strip=True)}\n")
        elif name == "li":
            lines.append(f"- {el.get_text(' ', strip=True)}")
        elif name in _BLOCK_TAGS and not el.find(list(_BLOCK_TAGS | {"li", "ul", "ol"})):
            text = el.get_text(" ", strip=True)
            if text:
                lines.append(f"\n{text}\n")
    text = "\n".join(lines)
    return title or _first_heading(text) or stem, text


# ---------------------------------------------------------------- csv


def _parse_csv(data: bytes, stem: str) -> tuple[str, str]:
    reader = csv.reader(io.StringIO(_decode(data)))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return stem, ""
    header, *body = rows
    # One line per record, "column: value" pairs: keeps each row self-describing for retrieval.
    lines = [
        "; ".join(f"{h.strip()}: {v.strip()}" for h, v in zip(header, row, strict=False) if v)
        for row in body
    ]
    return stem, f"# {stem}\n\n" + "\n".join(lines)


# ---------------------------------------------------------------- pdf


def _parse_pdf(data: bytes, stem: str) -> tuple[str, str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ParseError("encrypted PDFs are not supported")
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    meta_title = reader.metadata.title if reader.metadata else None
    return meta_title or stem, "\n\n".join(p for p in pages if p)


# ---------------------------------------------------------------- docx


def _parse_docx(data: bytes, stem: str) -> tuple[str, str]:
    from docx import Document as load_docx

    doc = load_docx(io.BytesIO(data))
    lines: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name if para.style is not None else "") or ""
        if match := re.fullmatch(r"Heading (\d)", style):
            lines.append(f"\n{'#' * int(match.group(1))} {text}\n")
        elif style == "Title":
            lines.append(f"\n# {text}\n")
        else:
            lines.append(f"\n{text}\n")
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    core_title = doc.core_properties.title or None
    text = "\n".join(lines)
    return core_title or _first_heading(text) or stem, text


_PARSERS: dict[str, Callable[[bytes, str], tuple[str, str]]] = {
    ".md": _parse_markdown,
    ".markdown": _parse_markdown,
    ".txt": _parse_text,
    ".html": _parse_html,
    ".htm": _parse_html,
    ".csv": _parse_csv,
    ".pdf": _parse_pdf,
    ".docx": _parse_docx,
}
