# 🧠 DocuQuiz AI — Technical Flashcard & Quiz Generator

Upload technical material (docs, papers, lecture notes, slides, source code) and DocuQuiz AI uses
Claude to build a study deck: a summary, a key-concept glossary, flashcards, and a quiz with explanations.

## Features

- **Many input formats** — PDF, Word (.docx), PowerPoint (.pptx), Markdown, text, HTML, Jupyter
  notebooks, CSV/JSON and common source-code files, or pasted text.
- **Page / slide range picker** — build a deck for one chapter of a long book.
- **Configurable generation** — number of cards and questions, question types
  (multiple choice, true/false, short answer), difficulty, focus topics, output language, depth.
- **Flashcard study mode** — flip cards, shuffle, filter by topic, mark "Got it" / "Still learning",
  progress bar of mastered cards.
- **Quiz mode** — instant scoring, explanations for every question, AI grading of short answers,
  "retry missed" rounds, score history.
- **Deck library** — every deck is saved automatically to the `decks/` folder and listed in the sidebar.
- **Export** — Anki import file, CSV (cards and quiz), Markdown study guide, printable HTML quiz with
  answer key (print → save as PDF), full JSON (re-importable).

## Run it (Windows)

1. Get an API key at <https://console.anthropic.com>.
2. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste the key in.
   (Or set the `ANTHROPIC_API_KEY` environment variable, or paste the key into the sidebar.)
3. Double-click **`run_app.bat`** — the app opens at <http://localhost:8501>.

No key yet? Click **Try the sample deck** in the sidebar to explore the study and quiz screens.

Manual start: `C:\Users\Admin\anaconda3\python.exe -m streamlit run app.py`
Other machines: `pip install -r requirements.txt` then `streamlit run app.py`.

## Project layout

```
docuquiz_ai/
├── app.py                 Streamlit UI (create, flashcards, quiz, export)
├── docuquiz/
│   ├── extract.py         Text extraction (PDF, DOCX, PPTX, text/code)
│   ├── generator.py       Claude calls: deck generation + short-answer grading
│   ├── storage.py         Save/load decks in decks/
│   └── exporters.py       Anki, CSV, Markdown, HTML, JSON
├── sample/sample_deck.json
├── tests/test_core.py     Offline tests:  python -m pytest tests
├── decks/                 Your saved decks (created automatically)
└── run_app.bat
```

## How generation works

The extracted text is sent to Claude (`claude-opus-5-5`) with a JSON schema
(structured outputs), so every response is valid, typed JSON: title, summary, key concepts,
flashcards and quiz questions. The document block is prompt-cached, so regenerating with different
settings within a few minutes costs less. If Claude declines a request, the API's server-side
fallback retries it on a fallback model.

"Depth" maps to Claude's effort setting: Fast = low, Balanced = medium, Thorough = high.

**Privacy:** document text is sent to Anthropic's API to generate the deck. Decks are stored locally only.

**Limits:** scanned/image-only PDFs have no extractable text — run OCR first. Very large selections
(over ~2.4M characters) must be split using the page range picker.
