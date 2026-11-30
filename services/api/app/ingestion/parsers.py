"""Local structural loaders. Source text is data and never invokes network or models."""

import hashlib
from io import BytesIO
import re
import unicodedata

from defusedxml import ElementTree
from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document
from pypdf import PdfReader

from .contracts import IngestionError, MAX_BYTES, ParsedSource, ParsedSpan, SECRET, SourceMetadata, Supplement

MAX_TEXT_CHARS = 8_000_000
MAX_UNITS = 5000
XLINK = "{http://www.w3.org/1999/xlink}href"


def _normalized(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _text(node, *, _strip=True):
    if node is None:
        return ""
    parts = [node.text or ""]
    for child in node:
        block = child.tag in ("p", "title", "sec", "list-item", "br", "break")
        if block and parts[-1] and not parts[-1].endswith("\n"):
            parts.append("\n")
        parts.append(_text(child, _strip=False))
        if block:
            parts.append("\n")
        parts.append(child.tail or "")
    text = "".join(parts)
    return text.strip() if _strip else text


def _first(node, path):
    return _text(node.find(path))


class JatsLoader(BaseLoader):
    """Yield one LangChain Document per preserved structural source unit."""

    def __init__(self, root):
        self.root = root
        self.warnings = []

    def lazy_load(self):
        table_count = 0

        def fragments(node):
            """Keep embedded tables out of otherwise inline paragraph text."""
            yield node.text or ""
            for child in node:
                if child.tag == "table-wrap":
                    yield child
                else:
                    block = child.tag in ("p", "title", "sec", "list-item", "br", "break")
                    if block:
                        yield "\n"
                    yield from fragments(child)
                    if block:
                        yield "\n"
                yield child.tail or ""

        def unit(node, path, kind, **extra):
            metadata = {"section_path": path, "kind": kind, "paragraph_id": node.get("id"), **extra}
            if not any(child.tag == "table-wrap" for child in node.iter() if child is not node):
                text = _text(node)
                if text:
                    yield Document(page_content=text, metadata=metadata)
                return
            pending = []
            for fragment in fragments(node):
                if isinstance(fragment, str):
                    pending.append(fragment)
                    continue
                text = "".join(pending).strip()
                if text:
                    yield Document(page_content=text, metadata=metadata)
                pending = []
                yield from table_unit(fragment, path)
            text = "".join(pending).strip()
            if text:
                yield Document(page_content=text, metadata=metadata)

        def table_unit(node, path):
            nonlocal table_count
            table_count += 1
            table_id = node.get("id") or f"table-{table_count}"
            caption = node.find("caption")
            if caption is not None:
                yield from unit(caption, path, "caption", table_id=table_id)
            table = node.find("table")
            row_nodes = [] if table is None else list(table.iter("tr"))
            rows = [[_text(cell) for cell in row if cell.tag in ("td", "th")] for row in row_nodes]
            # Only source markup can establish column headers. Body row labels
            # (a th followed by td cells) do not count as header rows.
            thead_rows = set() if table is None else {row for head in table.findall("thead") for row in head.iter("tr")}
            header_rows = 0
            for row in row_nodes:
                cells = [cell for cell in row if cell.tag in ("td", "th")]
                if cells and (row in thead_rows or all(cell.tag == "th" for cell in cells)):
                    header_rows += 1
                else:
                    break
            # Recursive row traversal also sees tables embedded inside a cell.
            # Their flattened rows can look rectangular while duplicating values
            # and losing the outer/inner relationship; retain only for review.
            nested_table = table is not None and any(child is not table for child in table.iter("table"))
            complex_table = table is None or nested_table or any(cell.get("rowspan", "1") != "1" or cell.get("colspan", "1") != "1" for cell in node.iter() if cell.tag in ("td", "th"))
            if rows and len({len(row) for row in rows}) != 1:
                complex_table = True
            if complex_table:
                self.warnings.append(f"complex_table:{table_id}:quantitative_extraction_excluded")
            if rows:
                yield Document(page_content="\n".join("\t".join(row) for row in rows), metadata={"section_path": path, "kind": "table", "table_id": table_id, "table_rows": rows, "table_header_rows": header_rows or None})
            elif table is None:
                self.warnings.append(f"table_unreadable:{table_id}")
            for foot in node.findall("table-wrap-foot"):
                yield from unit(foot, path, "paragraph", table_id=table_id)

        def walk(node, path, abstract=False):
            for child in node:
                tag = child.tag
                if tag == "sec":
                    title = _first(child, "title") or child.get("id") or "Untitled section"
                    yield from walk(child, [*path, title], abstract)
                elif tag == "title":
                    yield from unit(child, path, "heading")
                elif tag == "p":
                    yield from unit(child, path, "abstract" if abstract else "paragraph")
                elif tag == "caption":
                    yield from unit(child, path, "caption")
                elif tag == "table-wrap":
                    yield from table_unit(child, path)
                elif tag not in ("supplementary-material", "inline-supplementary-material", "label"):
                    yield from walk(child, path, abstract)

        article_meta = self.root.find("front/article-meta")
        if article_meta is not None:
            for abstract in article_meta.findall("abstract"):
                yield from walk(abstract, ["Abstract"], True)
        body = self.root.find("body")
        if body is not None:
            yield from walk(body, [])


class PdfLoader(BaseLoader):
    def __init__(self, data):
        self.reader = PdfReader(BytesIO(data), strict=True)
        self.warnings = ["pdf_layout_not_reconstructed:tables_require_review"]

    def lazy_load(self):
        if self.reader.is_encrypted:
            raise IngestionError("UNREADABLE_SOURCE")
        if len(self.reader.pages) > 1000:
            raise IngestionError("PARSE_FAILED")
        readable = 0
        for number, page in enumerate(self.reader.pages, 1):
            text = (page.extract_text() or "").strip()
            if len(re.sub(r"\s", "", text)) < 20 or not any(c.isalpha() for c in text):
                self.warnings.append(f"unreadable_pdf_page:{number}")
                continue
            readable += 1
            yield Document(page_content=text, metadata={"section_path": [f"Page {number}"], "kind": "paragraph", "page_label": str(number), "locator_quality": "page"})
        if not readable:
            raise IngestionError("UNREADABLE_SOURCE")


def _jats_metadata(root):
    meta = root.find("front/article-meta")
    if meta is None:
        return SourceMetadata(), None, None
    values = {}
    title = _first(meta, "title-group/article-title")
    if title:
        values["title"] = _normalized(title)
    authors = []
    for contributor in meta.findall("contrib-group/contrib"):
        if contributor.get("contrib-type") not in (None, "author"):
            continue
        name = contributor.find("name")
        if name is not None:
            full = " ".join(filter(None, [_first(name, "given-names"), _first(name, "surname")]))
        else:
            full = _first(contributor, "collab")
        if full:
            authors.append(_normalized(full))
    values["authors"] = authors
    for article_id in meta.findall("article-id"):
        kind, identifier = article_id.get("pub-id-type"), _text(article_id)
        if kind in ("doi", "pmid") and identifier:
            values[kind] = identifier
        elif kind in ("pmc", "pmcid") and identifier:
            values["pmcid"] = identifier if identifier.upper().startswith("PMC") else "PMC" + identifier
    year = next((value for date in meta.findall("pub-date") if (value := _first(date, "year"))), None)
    if year and re.fullmatch(r"\d{4}", year):
        values["publication_year"] = int(year)
    article_type = root.get("article-type", "")
    values["source_type"] = "primary_research" if article_type == "research-article" else "review" if article_type == "review-article" else "unknown"
    license_node = meta.find("permissions/license")
    label, href = None, None
    if license_node is not None:
        href = license_node.get(XLINK) or license_node.get("href")
        if not href:
            external = license_node.find(".//ext-link")
            href = external.get(XLINK) if external is not None else None
        statement = _normalized(_text(license_node))
        label = "CC BY 4.0" if href and "creativecommons.org/licenses/by/4.0" in href.lower() else statement[:200] or None
    return SourceMetadata(**values), label, href


def _assemble(loader, metadata, coverage, license_label=None, license_url=None, supplements=None):
    spans, parts, offset = [], [], 0
    for document in loader.lazy_load():
        raw = document.page_content.strip()
        if not raw:
            continue
        if SECRET.search(raw) or "\x00" in raw:
            raise IngestionError("SECRET_CONTENT")
        if len(spans) >= MAX_UNITS or offset + len(raw) > MAX_TEXT_CHARS:
            raise IngestionError("PARSE_FAILED")
        if parts:
            offset += 2
        normalized = _normalized(raw)
        span = ParsedSpan(**document.metadata, char_start=offset, char_end=offset + len(raw), raw_text=raw, normalized_text=normalized, normalized_text_hash=hashlib.sha256(normalized.encode()).hexdigest())
        spans.append(span)
        parts.append(raw)
        offset += len(raw)
    raw = "\n\n".join(parts)
    if not raw:
        raise IngestionError("UNREADABLE_SOURCE")
    return ParsedSource(metadata=metadata, coverage=coverage, raw_text=raw, normalized_text=_normalized(raw), spans=spans, warnings=loader.warnings, license_label=license_label, license_url=license_url, supplements=supplements or [])


def parse_source(data: bytes, media_type: str) -> ParsedSource:
    if len(data) > MAX_BYTES:
        raise IngestionError("TOO_LARGE")
    try:
        if media_type == "application/xml":
            if SECRET.search(data.decode("utf-8", errors="ignore")):
                raise IngestionError("SECRET_CONTENT")
            root = ElementTree.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
            # Strip namespace wrappers, preserving case-sensitive source IDs.
            for node in root.iter():
                node.tag = node.tag.rsplit("}", 1)[-1]
            if root.tag != "article":
                raise IngestionError("UNSUPPORTED_TYPE")
            metadata, label, href = _jats_metadata(root)
            supplements = []
            for node in root.iter():
                if node.tag in ("supplementary-material", "inline-supplementary-material"):
                    link = node.get(XLINK) or node.get("href")
                    if not link:
                        media = node.find("media")
                        link = media.get(XLINK) if media is not None else None
                    if link and not any(item.href == link for item in supplements):
                        supplements.append(Supplement(label=_first(node, "label") or "Supplement", href=link))
            has_body = root.find("body") is not None and any(_text(node) for node in root.findall("body//p"))
            coverage = "full_text" if has_body else "abstract_only"
            return _assemble(JatsLoader(root), metadata, coverage, label, href, supplements)
        if media_type == "application/pdf":
            if not data.startswith(b"%PDF-"):
                raise IngestionError("UNSUPPORTED_TYPE")
            return _assemble(PdfLoader(data), SourceMetadata(), "full_text")
        raise IngestionError("UNSUPPORTED_TYPE")
    except IngestionError:
        raise
    except Exception:
        raise IngestionError("PARSE_FAILED") from None
