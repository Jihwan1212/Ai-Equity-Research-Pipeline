"""Turn raw filings into numbered passages that extracted items can cite."""

import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree, html

PASSAGE_CHARS = 1500
CHUNK_CHARS = 120_000
BLOCKS = {"p", "div", "table", "tr", "title", "li", "ul", "ol", "h1", "h2", "h3", "h4",
          "h5", "h6", "center", "hr", "body", "section-1", "section-2", "section-3"}
CELLS = {"td", "th", "te", "tu"}
HEADING = re.compile(r"^(item\s+\d+[a-c]?\.|[IVX]+\.\s)", re.I)

# DART chapters II (business) and IV (MD&A) in full; from III, only these sections.
DART_FINANCIALS = re.compile(
    r"^1\. 요약재무정보|^2-\d\. 연결|"
    r"(영업부문|부문별 보고|재고자산|유형자산|차입금|매출액|우발|보고기간 후).*\(연결\)$")


@dataclass
class Passage:
    id: str
    section: str
    text: str


def clean(text):
    return " ".join(text.split())


def tag(element):
    return element.tag.lower() if isinstance(element.tag, str) else ""


def cell_text(element):
    """Text of a table cell; line breaks and nested blocks separate words, inline tags do not."""
    if not tag(element):
        return ""
    if tag(element) == "br":
        return " "
    text = (element.text or "") + "".join(cell_text(e) + (e.tail or "") for e in element)
    return f" {text} " if tag(element) in BLOCKS else text


def is_heading(name, text):
    if name == "tr" or len(text) >= 120:
        return False
    return bool(HEADING.match(text)) or (
        text.isupper() and len(text) >= 8 and text[0].isalpha())


def read_blocks(root):
    """Yield (tag, text) for each paragraph, heading and innermost table row."""
    buffer = []

    def flush(name):
        text = clean("".join(buffer))
        buffer.clear()
        if text:
            yield name, text

    def walk(element):
        name = tag(element)
        if not name or name in ("script", "style", "ix:header"):
            return
        if name == "tr" and not any(tag(e) == "table" for e in element.iterdescendants()):
            yield from flush("p")
            cells = [clean(cell_text(e)) for e in element if tag(e) in CELLS]
            row = " | ".join(cell for cell in cells if cell)
            if row:
                yield "tr", row
            return
        is_block = name in BLOCKS or name in CELLS
        if is_block:
            yield from flush("p")
        elif name == "br":
            buffer.append(" ")
        buffer.append(element.text or "")
        for child in element:
            yield from walk(child)
            buffer.append(child.tail or "")
        if is_block:
            yield from flush(name)

    yield from walk(root)
    yield from flush("p")


def read_edgar(path):
    section = ""
    for name, text in read_blocks(html.fromstring(path.read_bytes())):
        if is_heading(name, text):
            section = text
        yield section, text


def read_dart(path):
    root = etree.fromstring(path.read_bytes(), etree.XMLParser(recover=True, huge_tree=True))
    chapter = section = ""
    for name, text in read_blocks(root):
        if name == "title":
            match = re.match(r"([IVX]+)\. ", text)
            chapter = match.group(1) if match else chapter
            section = text
        if chapter in ("II", "IV") or (chapter == "III" and DART_FINANCIALS.search(section)):
            yield section, text


def read_passages(path):
    path = Path(path)
    blocks = read_dart(path) if path.suffix == ".xml" else read_edgar(path)
    passages, lines, current = [], [], ""

    def close():
        if lines:
            passages.append(Passage(f"P{len(passages) + 1:04d}", current, "\n".join(lines)))
            lines.clear()

    for section, text in blocks:
        if section != current or sum(map(len, lines)) + len(text) > PASSAGE_CHARS:
            close()
        current = section
        lines.append(text)
    close()
    return passages


def render(passages):
    parts, section = [], None
    for passage in passages:
        if passage.section != section:
            section = passage.section
            parts.append(f"## {section}")
        parts.append(f"[{passage.id}]\n{passage.text}")
    return "\n\n".join(parts)


def split_chunks(passages):
    chunks, size = [[]], 0
    for passage in passages:
        if chunks[-1] and size + len(passage.text) > CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(passage)
        size += len(passage.text)
    return [chunk for chunk in chunks if chunk]
