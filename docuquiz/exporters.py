"""Export decks to Anki (tab-separated), CSV, Markdown, JSON and a printable HTML quiz."""
from __future__ import annotations

import csv
import html
import io
import json

LETTERS = "ABCDEFGH"


def to_anki_tsv(deck: dict) -> str:
    """Anki 'Import File' format: front<TAB>back<TAB>tags, with HTML line breaks."""
    lines = ["#separator:tab", "#html:true", "#tags column:3"]
    for c in deck.get("flashcards", []):
        front = html.escape(c["front"]).replace("\n", "<br>")
        back = html.escape(c["back"]).replace("\n", "<br>")
        tags = " ".join(
            t.replace(" ", "_") for t in ("docuquiz", c.get("topic", ""), c.get("difficulty", "")) if t
        )
        lines.append(f"{front}\t{back}\t{tags}")
    return "\n".join(lines) + "\n"


def flashcards_csv(deck: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["front", "back", "topic", "difficulty", "source"])
    for c in deck.get("flashcards", []):
        w.writerow([c["front"], c["back"], c.get("topic", ""), c.get("difficulty", ""), c.get("source_hint", "")])
    return buf.getvalue()


def quiz_csv(deck: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["type", "question", "A", "B", "C", "D", "correct", "answer", "explanation", "topic", "difficulty"])
    for q in deck.get("quiz", []):
        opts = (q["options"] + ["", "", "", ""])[:4]
        correct = LETTERS[q["correct_index"]] if q["correct_index"] >= 0 else ""
        w.writerow([q["type"], q["question"], *opts, correct, q["model_answer"], q["explanation"],
                    q.get("topic", ""), q.get("difficulty", "")])
    return buf.getvalue()


def to_json(deck: dict) -> str:
    return json.dumps(deck, ensure_ascii=False, indent=2)


def to_markdown(deck: dict) -> str:
    out = [f"# {deck.get('title', 'Study deck')}", ""]
    if deck.get("meta", {}).get("source"):
        out += [f"*Source: {deck['meta']['source']}*", ""]
    out += ["## Summary", "", deck.get("summary", ""), ""]
    if deck.get("key_concepts"):
        out += ["## Key concepts", ""]
        out += [f"- **{k['term']}** — {k['definition']}" for k in deck["key_concepts"]]
        out.append("")
    out += ["## Flashcards", ""]
    for i, c in enumerate(deck.get("flashcards", []), 1):
        out += [f"### {i}. {c['front']}", "", c["back"], "",
                f"*{c.get('topic', '')} · {c.get('difficulty', '')}*", ""]
    out += ["## Quiz", ""]
    for i, q in enumerate(deck.get("quiz", []), 1):
        out += [f"**Q{i}. {q['question']}**", ""]
        for j, o in enumerate(q["options"]):
            out.append(f"- {LETTERS[j]}. {o}")
        out.append("")
    out += ["## Answer key", ""]
    for i, q in enumerate(deck.get("quiz", []), 1):
        ans = f"{LETTERS[q['correct_index']]}. " if q["correct_index"] >= 0 else ""
        out += [f"**Q{i}.** {ans}{q['model_answer']}  ", f"{q['explanation']}", ""]
    return "\n".join(out)


def to_printable_html(deck: dict) -> str:
    e = html.escape
    qs = []
    for i, q in enumerate(deck.get("quiz", []), 1):
        opts = "".join(f"<li>{LETTERS[j]}. {e(o)}</li>" for j, o in enumerate(q["options"]))
        blank = "" if q["options"] else "<div class='blank'></div>"
        qs.append(f"<div class='q'><b>Q{i}.</b> {e(q['question'])}<ul>{opts}</ul>{blank}</div>")
    keys = []
    for i, q in enumerate(deck.get("quiz", []), 1):
        ans = f"{LETTERS[q['correct_index']]}. " if q["correct_index"] >= 0 else ""
        keys.append(f"<p><b>Q{i}.</b> {e(ans + q['model_answer'])}<br><small>{e(q['explanation'])}</small></p>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{e(deck.get('title', 'Quiz'))}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:800px;margin:2em auto;line-height:1.5;color:#222}}
.q{{margin:1.2em 0;page-break-inside:avoid}} ul{{list-style:none;padding-left:1.2em}}
.blank{{border-bottom:1px solid #999;height:3em;margin:.5em 1.2em}} .key{{page-break-before:always}}
small{{color:#555}}</style></head><body>
<h1>{e(deck.get('title', 'Quiz'))}</h1><p>Name: ____________________ &nbsp; Score: ______ / {len(deck.get('quiz', []))}</p>
{''.join(qs)}<div class="key"><h2>Answer key</h2>{''.join(keys)}</div></body></html>"""
