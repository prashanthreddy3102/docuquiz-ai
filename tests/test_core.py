"""Offline tests (no API calls). Run:  python -m pytest tests"""
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from docuquiz import exporters, storage
from docuquiz.extract import ExtractionError, extract, from_text
from docuquiz.generator import DECK_SCHEMA, GenerationSettings, _normalize, build_instructions

SAMPLE = json.loads((Path(__file__).resolve().parent.parent / "sample" / "sample_deck.json").read_text("utf-8"))


def _docx(paragraphs):
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document {ns}><w:body>{body}</w:body></w:document>")
    return buf.getvalue()


def _pptx(slides):
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, s in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", f"<root {ns}><a:p><a:r><a:t>{s}</a:t></a:r></a:p></root>")
    return buf.getvalue()


def test_docx_extraction():
    doc = extract("notes.docx", _docx(["TCP is reliable.", "UDP is not."]))
    assert "TCP is reliable." in doc.text and "UDP is not." in doc.text


def test_pptx_slide_order():
    doc = extract("deck.pptx", _pptx([f"Slide {i}" for i in range(1, 12)]))
    assert doc.pages[0] == "Slide 1" and doc.pages[10] == "Slide 11"
    assert "[Slide 2]" in doc.page_range(2, 3)


def test_text_and_errors():
    assert extract("a.md", b"# Title\n\nBody text").word_count == 4
    with pytest.raises(ExtractionError):
        extract("empty.txt", b"   ")
    with pytest.raises(ExtractionError):
        extract("x.exe", b"MZ")
    with pytest.raises(ExtractionError):
        extract("bad.docx", b"not a zip")
    assert len(from_text("para\n\n" * 3000).pages) > 1


def test_pdf_extraction():
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ExtractionError, match="No readable text"):
        extract("scan.pdf", buf.getvalue())


def test_normalize_repairs_bad_indices():
    deck = {"flashcards": [{"front": "f", "back": "b"}], "quiz": [
        {"type": "mcq", "question": "q", "options": ["a", "b"], "correct_index": 7, "model_answer": "b"},
        {"type": "mcq", "question": "q", "options": ["a", "b"], "correct_index": 9, "model_answer": "zzz"},
        {"type": "true_false", "question": "q", "options": [], "correct_index": 0, "model_answer": "False"},
        {"type": "short_answer", "question": "q", "options": ["x"], "correct_index": 2, "model_answer": "m"},
    ]}
    out = _normalize(deck)
    assert [q["correct_index"] for q in out["quiz"]] == [1, 1, -1]
    assert out["quiz"][1]["options"] == ["True", "False"]
    assert out["quiz"][2]["options"] == []
    assert all("id" in c for c in out["flashcards"])


def test_schema_is_strict():
    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False
            assert set(s["required"]) == set(s["properties"])
            for v in s["properties"].values():
                walk(v)
        if s.get("type") == "array":
            walk(s["items"])
    walk(DECK_SCHEMA)


def test_instructions():
    text = build_instructions(GenerationSettings(num_flashcards=7, num_questions=3,
                                                 question_types=("mcq",), focus="sockets"))
    assert "Exactly 7 flashcards" in text and "Exactly 3 quiz" in text and "sockets" in text
    assert "True / False" not in text


def test_exporters():
    tsv = exporters.to_anki_tsv(SAMPLE)
    assert tsv.count("\n") == 3 + len(SAMPLE["flashcards"])
    assert "Answer key" in exporters.to_markdown(SAMPLE)
    assert exporters.quiz_csv(SAMPLE).splitlines()[0].startswith("type,question")
    assert "<html>" in exporters.to_printable_html(SAMPLE)
    assert json.loads(exporters.to_json(SAMPLE))["title"] == SAMPLE["title"]


def test_storage_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DECKS_DIR", tmp_path)
    deck = dict(SAMPLE, meta={"id": "abc123", "created": "2026-01-01", "source": "s"})
    storage.save_deck(deck)
    assert storage.list_decks()[0]["id"] == "abc123"
    assert storage.load_deck("abc123")["title"] == SAMPLE["title"]
    storage.delete_deck("abc123")
    assert storage.list_decks() == []
