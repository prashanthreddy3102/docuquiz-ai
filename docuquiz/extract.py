"""Text extraction from uploaded documents.

Supports PDF (pypdf), DOCX and PPTX (parsed straight from the Office Open XML
zip with the standard library, so no compiled lxml dependency), and plain
text formats (TXT, MD, code files, CSV, JSON, HTML).
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

TEXT_EXTENSIONS = {
    "txt", "md", "markdown", "rst", "csv", "json", "yaml", "yml", "html", "htm", "xml",
    "py", "js", "ts", "java", "c", "cpp", "h", "cs", "go", "rs", "rb", "php", "sql", "sh", "ipynb",
}
SUPPORTED_EXTENSIONS = sorted(TEXT_EXTENSIONS | {"pdf", "docx", "pptx"})

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


class ExtractionError(Exception):
    """Raised when a file can't be read; the message is shown to the user."""


@dataclass
class ExtractedDoc:
    name: str
    kind: str
    pages: list[str] = field(default_factory=list)   # one entry per page/slide/section

    @property
    def text(self) -> str:
        return "\n\n".join(p for p in self.pages if p.strip())

    @property
    def char_count(self) -> int:
        return len(self.text)

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    def page_range(self, start: int, end: int) -> str:
        """1-indexed, inclusive page range."""
        start = max(1, start)
        end = min(len(self.pages), end)
        parts = []
        for i in range(start - 1, end):
            if self.pages[i].strip():
                label = "Slide" if self.kind == "pptx" else "Page"
                parts.append(f"[{label} {i + 1}]\n{self.pages[i]}")
        return "\n\n".join(parts)


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover
        raise ExtractionError("PDF support needs the 'pypdf' package (pip install pypdf).") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:
                raise ExtractionError("This PDF is password-protected. Remove the password and try again.") from e
        pages = []
        for page in reader.pages:
            try:
                pages.append(_clean(page.extract_text() or ""))
            except Exception:
                pages.append("")
        return pages
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"Could not read this PDF ({type(e).__name__}).") from e


def _extract_docx(data: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise ExtractionError("This doesn't look like a valid .docx file.") from e
    root = ET.fromstring(xml)
    sections: list[str] = []
    current: list[str] = []
    for para in root.iter(f"{_W_NS}p"):
        bits = []
        for node in para.iter():
            if node.tag == f"{_W_NS}t" and node.text:
                bits.append(node.text)
            elif node.tag == f"{_W_NS}tab":
                bits.append("\t")
            elif node.tag in (f"{_W_NS}br", f"{_W_NS}cr"):
                bits.append("\n")
        line = "".join(bits).strip()
        style = para.find(f"{_W_NS}pPr/{_W_NS}pStyle")
        is_heading = style is not None and "heading" in (style.get(f"{_W_NS}val") or "").lower()
        # Start a new "page" at each heading once the current one is reasonably long,
        # so page-range selection is still useful for Word files.
        if is_heading and sum(len(c) for c in current) > 3000:
            sections.append(_clean("\n".join(current)))
            current = []
        if line:
            current.append(("## " + line) if is_heading else line)
    if current:
        sections.append(_clean("\n".join(current)))
    return sections or [""]


def _extract_pptx(data: bytes) -> list[str]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ExtractionError("This doesn't look like a valid .pptx file.") from e
    with z:
        names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
        slides = []
        for n in names:
            root = ET.fromstring(z.read(n))
            paras = []
            for p in root.iter(f"{_A_NS}p"):
                t = "".join(node.text or "" for node in p.iter(f"{_A_NS}t")).strip()
                if t:
                    paras.append(t)
            slides.append(_clean("\n".join(paras)))
        return slides


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_notebook(text: str) -> list[str]:
    import json
    try:
        nb = json.loads(text)
    except ValueError:
        return [text]
    cells = []
    for cell in nb.get("cells", []):
        src = cell.get("source", "")
        src = "".join(src) if isinstance(src, list) else str(src)
        if src.strip():
            prefix = "```python\n" if cell.get("cell_type") == "code" else ""
            suffix = "\n```" if prefix else ""
            cells.append(prefix + src + suffix)
    return [_clean("\n\n".join(cells))]


def _split_long_text(text: str, target: int = 4000) -> list[str]:
    """Split plain text into pseudo-pages on paragraph boundaries."""
    paras = re.split(r"\n\s*\n", text)
    pages, buf, size = [], [], 0
    for p in paras:
        if size + len(p) > target and buf:
            pages.append("\n\n".join(buf))
            buf, size = [], 0
        buf.append(p)
        size += len(p)
    if buf:
        pages.append("\n\n".join(buf))
    return [_clean(p) for p in pages] or [""]


def extract(name: str, data: bytes) -> ExtractedDoc:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else "txt"
    if ext == "pdf":
        pages = _extract_pdf(data)
    elif ext == "docx":
        pages = _extract_docx(data)
    elif ext == "pptx":
        pages = _extract_pptx(data)
    elif ext in TEXT_EXTENSIONS:
        text = _decode(data)
        if ext in ("html", "htm"):
            text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
            text = re.sub(r"<[^>]+>", " ", text)
        pages = _extract_notebook(text) if ext == "ipynb" else _split_long_text(_clean(text))
        if ext == "ipynb":
            pages = _split_long_text(pages[0])
    else:
        raise ExtractionError(f"Unsupported file type '.{ext}'. Supported: {', '.join(SUPPORTED_EXTENSIONS)}")

    doc = ExtractedDoc(name=name, kind=ext, pages=pages)
    if not doc.text.strip():
        hint = (" It may be a scanned/image-only PDF; run it through OCR first."
                if ext == "pdf" else "")
        raise ExtractionError(f"No readable text found in '{name}'.{hint}")
    return doc


def from_text(text: str, name: str = "Pasted text") -> ExtractedDoc:
    text = _clean(text)
    if not text:
        raise ExtractionError("The pasted text is empty.")
    return ExtractedDoc(name=name, kind="txt", pages=_split_long_text(text))
