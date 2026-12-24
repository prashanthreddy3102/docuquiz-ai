"""DocuQuiz AI — Technical Flashcard & Quiz Generator (Streamlit app)."""
from __future__ import annotations

import html
import json
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from docuquiz import exporters, storage
from docuquiz.extract import SUPPORTED_EXTENSIONS, ExtractionError, extract, from_text
from docuquiz.generator import (DIFFICULTIES, EFFORT_LEVELS, MAX_DOC_CHARS, QUESTION_TYPES,
                                GenerationError, GenerationSettings, generate_deck,
                                grade_short_answers)

APP_DIR = Path(__file__).resolve().parent
SAMPLE_DECK = APP_DIR / "sample" / "sample_deck.json"
LETTERS = "ABCDEFGH"

st.set_page_config(page_title="DocuQuiz AI", page_icon="🧠", layout="wide")

st.markdown("""
<style>
.flashcard {border-radius: 16px; padding: 2.2rem 2rem; min-height: 230px; display: flex;
  flex-direction: column; justify-content: center; font-size: 1.25rem; line-height: 1.55;
  box-shadow: 0 4px 18px rgba(0,0,0,.08); border: 1px solid rgba(128,128,128,.25);}
.flashcard.front {background: linear-gradient(135deg, rgba(99,102,241,.10), rgba(56,189,248,.10));}
.flashcard.back  {background: linear-gradient(135deg, rgba(16,185,129,.12), rgba(250,204,21,.10));}
.flashcard .label {font-size: .75rem; text-transform: uppercase; letter-spacing: .08em; opacity: .6; margin-bottom: .6rem;}
.flashcard pre {white-space: pre-wrap; font-size: .95rem;}
.pill {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .75rem;
  border: 1px solid rgba(128,128,128,.35); margin-right: 6px; opacity: .85;}
.correct {color: #059669; font-weight: 600;} .wrong {color: #dc2626; font-weight: 600;}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- helpers
def api_key() -> str | None:
    key = None
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # no secrets.toml at all
        pass
    return key or os.environ.get("ANTHROPIC_API_KEY") or st.session_state.get("saved_api_key") or None


def set_deck(deck: dict) -> None:
    deck.setdefault("progress", {"known": [], "learning": []})
    deck.setdefault("history", [])
    st.session_state.deck = deck
    st.session_state.fc_order = list(range(len(deck.get("flashcards", []))))
    st.session_state.fc_pos = 0
    st.session_state.fc_flipped = False
    reset_quiz()


def reset_quiz(only_ids: list[str] | None = None) -> None:
    st.session_state.quiz_submitted = False
    st.session_state.quiz_only = only_ids
    st.session_state.quiz_round = st.session_state.get("quiz_round", 0) + 1
    st.session_state.ai_grades = {}


def persist() -> None:
    deck = st.session_state.get("deck")
    if deck and deck.get("meta", {}).get("id") and not deck["meta"].get("sample"):
        storage.save_deck(deck)


def md_card(text: str) -> str:
    """Escape card text for the HTML card, keeping fenced code blocks readable."""
    parts = text.split("```")
    out = []
    for i, part in enumerate(parts):
        if i % 2:  # inside a code fence: drop the language tag line
            code = part.split("\n", 1)[1] if "\n" in part else part
            out.append(f"<pre><code>{html.escape(code.strip())}</code></pre>")
        else:
            out.append(html.escape(part).replace("\n", "<br>"))
    return "".join(out)


def _save_key() -> None:
    # Copy out of the widget's state so the key survives when the input isn't on screen.
    st.session_state.saved_api_key = st.session_state.get("user_api_key", "").strip()


def load_sample() -> None:
    sample = json.loads(SAMPLE_DECK.read_text(encoding="utf-8"))
    sample.setdefault("meta", {})["sample"] = True
    set_deck(sample)
    st.rerun()


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🧠 DocuQuiz AI")
    st.caption("Turn technical documents into flashcards and quizzes.")

    if api_key():
        st.success("Claude API key found", icon="🔑")
    else:
        st.warning("No API key set — add one on the Create page", icon="🔑")

    st.divider()
    st.subheader("📚 My decks")
    decks = storage.list_decks()
    if not decks:
        st.caption("Decks you generate are saved here automatically.")
    for d in decks[:30]:
        c1, c2 = st.columns([5, 1])
        if c1.button(f"{d['title']}", key=f"open_{d['id']}", width="stretch",
                     help=f"{d['source']} · {d['cards']} cards · {d['questions']} questions"):
            loaded = storage.load_deck(d["id"])
            if loaded:
                set_deck(loaded)
                st.rerun()
        if c2.button("🗑", key=f"del_{d['id']}", help="Delete deck"):
            storage.delete_deck(d["id"])
            if st.session_state.get("deck", {}).get("meta", {}).get("id") == d["id"]:
                st.session_state.pop("deck", None)
            st.rerun()

    if SAMPLE_DECK.exists() and st.button("Try the sample deck", width="stretch"):
        load_sample()

    if st.session_state.get("deck") and st.button("➕ New deck", type="primary", width="stretch"):
        st.session_state.pop("deck", None)
        st.rerun()


# ---------------------------------------------------------------- create view
def create_view() -> None:
    st.header("Create a study deck")
    st.write("Upload technical material — docs, papers, lecture notes, slides or source code — "
             "and Claude builds flashcards and a quiz from it.")

    c1, c2 = st.columns([3, 2])
    with c1:
        if not api_key():
            st.info("**To generate from your own files you need an Anthropic API key** "
                    "(get one at console.anthropic.com). Paste it here — it's used for this session only.",
                    icon="🔑")
            st.text_input("Anthropic API key", type="password", key="user_api_key",
                          placeholder="sk-ant-...", on_change=_save_key)
    with c2:
        if SAMPLE_DECK.exists():
            st.success("**Just want to try it?** Open a ready-made deck and play the quiz now — no key needed.",
                       icon="🎮")
            if st.button("▶ Play the sample quiz", type="primary", width="stretch"):
                load_sample()
    st.divider()

    src = st.radio("Source", ["Upload a file", "Paste text"], horizontal=True, label_visibility="collapsed")
    doc = None
    if src == "Upload a file":
        up = st.file_uploader("Document", type=SUPPORTED_EXTENSIONS,
                              help="PDF, Word, PowerPoint, Markdown, text, notebooks and code files.")
        if up is not None:
            cache_key = f"{up.name}:{up.size}"
            if st.session_state.get("doc_key") != cache_key:
                try:
                    with st.spinner("Reading document…"):
                        st.session_state.doc = extract(up.name, up.getvalue())
                    st.session_state.doc_key = cache_key
                except ExtractionError as e:
                    st.error(str(e))
                    st.session_state.pop("doc", None)
                    st.session_state.doc_key = None
            doc = st.session_state.get("doc")
    else:
        pasted = st.text_area("Paste your material", height=260,
                              placeholder="Paste documentation, notes, an article or code…")
        if pasted.strip():
            try:
                doc = from_text(pasted)
            except ExtractionError as e:
                st.error(str(e))

    if not doc:
        return

    n_pages = len(doc.pages)
    unit = "slides" if doc.kind == "pptx" else "pages" if doc.kind == "pdf" else "sections"
    st.info(f"**{doc.name}** — {doc.word_count:,} words across {n_pages} {unit}.", icon="📄")

    text = doc.text
    if n_pages > 1:
        start, end = st.slider(f"Use {unit}", 1, n_pages, (1, n_pages),
                               help="Pick a chapter or section to focus the deck on.")
        if (start, end) != (1, n_pages):
            text = doc.page_range(start, end)
            st.caption(f"Selected {len(text.split()):,} words.")
    with st.expander("Preview extracted text"):
        st.text(text[:5000] + ("\n…" if len(text) > 5000 else ""))

    if len(text) > MAX_DOC_CHARS:
        st.error(f"The selection is too long for one request ({len(text):,} characters; the limit is about "
                 f"{MAX_DOC_CHARS:,}). Narrow the range above and build one deck per part.")
        return

    st.subheader("Settings")
    c1, c2, c3 = st.columns(3)
    n_cards = c1.slider("Flashcards", 0, 60, 15, step=5)
    n_q = c2.slider("Quiz questions", 0, 40, 10, step=5)
    difficulty = c3.selectbox("Difficulty", DIFFICULTIES, index=DIFFICULTIES.index("Mixed"))
    qtypes = st.multiselect("Question types", list(QUESTION_TYPES), default=list(QUESTION_TYPES),
                            format_func=lambda k: QUESTION_TYPES[k])
    c4, c5 = st.columns([2, 1])
    focus = c4.text_input("Focus on (optional)", placeholder="e.g. error handling, time complexity, chapter 3 APIs")
    effort = c5.select_slider("Depth", list(EFFORT_LEVELS), value="Balanced",
                              help="Thorough takes longer and costs more, but writes trickier questions.")
    language = st.text_input("Output language", value="English")

    if n_cards == 0 and n_q == 0:
        st.warning("Choose at least one flashcard or quiz question.")
        return
    if n_q and not qtypes:
        st.warning("Pick at least one question type.")
        return

    key = api_key()
    if st.button("✨ Generate deck", type="primary", disabled=not key):
        settings = GenerationSettings(num_flashcards=n_cards, num_questions=n_q,
                                      question_types=tuple(qtypes) or ("mcq",), difficulty=difficulty,
                                      focus=focus, effort_label=effort, language=language or "English")
        status = st.status("Claude is reading your document and writing questions…", expanded=False)
        progress = st.empty()

        def on_progress(chars: int) -> None:
            progress.caption(f"Writing… {chars:,} characters so far")

        try:
            deck = generate_deck(key, doc.name, text, settings, on_progress=on_progress)
        except GenerationError as e:
            status.update(label="Generation failed", state="error")
            progress.empty()
            st.error(str(e))
            return
        progress.empty()
        status.update(label="Done!", state="complete")
        set_deck(deck)
        persist()
        st.rerun()
    if not key:
        st.caption("Add an Anthropic API key in the sidebar to generate decks.")


# ---------------------------------------------------------------- deck views
def overview_tab(deck: dict) -> None:
    st.markdown(deck.get("summary", ""))
    meta = deck.get("meta", {})
    prog = deck.get("progress", {})
    known = len(prog.get("known", []))
    total = len(deck.get("flashcards", []))
    hist = deck.get("history", [])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Flashcards", total)
    c2.metric("Quiz questions", len(deck.get("quiz", [])))
    c3.metric("Cards mastered", f"{known}/{total}" if total else "—")
    c4.metric("Best quiz score", f"{max(h['pct'] for h in hist):.0f}%" if hist else "—")
    if deck.get("key_concepts"):
        st.subheader("Key concepts")
        for k in deck["key_concepts"]:
            st.markdown(f"**{k['term']}** — {k['definition']}")
    if hist:
        st.subheader("Quiz history")
        st.dataframe([{"When": h["when"][:16].replace("T", " "), "Score": f"{h['score']}/{h['total']}",
                       "Percent": f"{h['pct']:.0f}%"} for h in reversed(hist)],
                     hide_index=True, width="stretch")
    if meta.get("usage"):
        u = meta["usage"]
        st.caption(f"Generated {meta.get('created', '')[:10]} from *{meta.get('source', '')}* with "
                   f"{meta.get('model', '')} · {u['input_tokens']:,} input / {u['output_tokens']:,} output tokens")


def flashcards_tab(deck: dict) -> None:
    cards = deck.get("flashcards", [])
    if not cards:
        st.info("This deck has no flashcards.")
        return
    prog = deck["progress"]
    known, learning = set(prog.get("known", [])), set(prog.get("learning", []))

    c1, c2, c3 = st.columns([2, 2, 3])
    mode = c1.selectbox("Show", ["All cards", "Still learning", "Not yet reviewed"], key="fc_filter")
    topics = sorted({c.get("topic", "") for c in cards if c.get("topic")})
    topic = c2.selectbox("Topic", ["All topics"] + topics, key="fc_topic")
    if c3.button("🔀 Shuffle"):
        random.shuffle(st.session_state.fc_order)
        st.session_state.fc_pos, st.session_state.fc_flipped = 0, False

    def visible(i: int) -> bool:
        c = cards[i]
        if topic != "All topics" and c.get("topic") != topic:
            return False
        if mode == "Still learning":
            return c["id"] in learning
        if mode == "Not yet reviewed":
            return c["id"] not in known and c["id"] not in learning
        return True

    order = [i for i in st.session_state.fc_order if i < len(cards) and visible(i)]
    if not order:
        st.success("Nothing to show with these filters. 🎉")
        return
    pos = min(st.session_state.fc_pos, len(order) - 1)
    card = cards[order[pos]]

    st.progress(len(known) / len(cards), text=f"Mastered {len(known)} of {len(cards)}")
    flipped = st.session_state.fc_flipped
    side, label = ("back", "Answer") if flipped else ("front", "Question")
    body = card["back"] if flipped else card["front"]
    st.markdown(
        f"<div class='flashcard {side}'><div class='label'>{label} · {pos + 1} / {len(order)}</div>"
        f"<div>{md_card(body)}</div></div>", unsafe_allow_html=True)
    st.markdown(f"<span class='pill'>{html.escape(card.get('topic', ''))}</span>"
                f"<span class='pill'>{html.escape(card.get('difficulty', ''))}</span>"
                + (f"<span class='pill'>📍 {html.escape(card['source_hint'])}</span>" if card.get("source_hint") else ""),
                unsafe_allow_html=True)
    st.write("")

    b1, b2, b3, b4, b5 = st.columns(5)
    if b1.button("⬅ Prev", width="stretch", disabled=pos == 0):
        st.session_state.fc_pos, st.session_state.fc_flipped = pos - 1, False
        st.rerun()
    if b2.button("🔄 Flip", type="primary", width="stretch"):
        st.session_state.fc_flipped = not flipped
        st.rerun()

    def mark(as_known: bool) -> None:
        cid = card["id"]
        k, l = set(prog.get("known", [])), set(prog.get("learning", []))
        (k.add if as_known else l.add)(cid)
        (l.discard if as_known else k.discard)(cid)
        prog["known"], prog["learning"] = sorted(k), sorted(l)
        persist()
        # Move on; if the card drops out of the current filter, the same index shows the next one.
        still_visible = (mode == "All cards") or (mode == "Still learning" and not as_known)
        st.session_state.fc_pos = pos + 1 if still_visible and pos + 1 < len(order) else pos
        st.session_state.fc_flipped = False

    if b3.button("😕 Still learning", width="stretch"):
        mark(False)
        st.rerun()
    if b4.button("✅ Got it", width="stretch"):
        mark(True)
        st.rerun()
    if b5.button("Next ➡", width="stretch", disabled=pos >= len(order) - 1):
        st.session_state.fc_pos, st.session_state.fc_flipped = pos + 1, False
        st.rerun()

    with st.expander("All cards (table)"):
        st.dataframe([{"Front": c["front"], "Back": c["back"], "Topic": c.get("topic", ""),
                       "Status": "Mastered" if c["id"] in known else "Learning" if c["id"] in learning else "New"}
                      for c in cards], hide_index=True, width="stretch")
    if st.button("Reset card progress"):
        prog["known"], prog["learning"] = [], []
        persist()
        st.rerun()


def quiz_tab(deck: dict) -> None:
    quiz = deck.get("quiz", [])
    if not quiz:
        st.info("This deck has no quiz questions.")
        return
    only = st.session_state.get("quiz_only")
    questions = [q for q in quiz if not only or q["id"] in only]
    rnd = st.session_state.quiz_round
    submitted = st.session_state.quiz_submitted
    if only:
        st.info(f"Retrying {len(questions)} question(s) you missed.")

    with st.form(f"quiz_{rnd}"):
        for i, q in enumerate(questions, 1):
            st.markdown(f"**Q{i}. {q['question']}**")
            st.caption(f"{QUESTION_TYPES.get(q['type'], q['type']).split(' (')[0]} · {q.get('difficulty', '')} · {q.get('topic', '')}")
            k = f"ans_{rnd}_{q['id']}"
            if q["options"]:
                st.radio("Answer", list(range(len(q["options"]))), index=None, key=k,
                         format_func=lambda j, q=q: f"{LETTERS[j]}. {q['options'][j]}",
                         label_visibility="collapsed", disabled=submitted)
            else:
                st.text_area("Your answer", key=k, height=80, label_visibility="collapsed", disabled=submitted)
            st.write("")
        done = st.form_submit_button("Submit answers", type="primary", disabled=submitted)
    if done:
        st.session_state.quiz_submitted = True
        st.rerun()
    if not submitted:
        return

    # ----- results
    grades = st.session_state.ai_grades
    short = [q for q in questions if not q["options"]]
    score, missed = 0.0, []
    for q in questions:
        a = st.session_state.get(f"ans_{rnd}_{q['id']}")
        if q["options"]:
            ok = a == q["correct_index"]
            score += ok
            if not ok:
                missed.append(q["id"])
        else:
            g = grades.get(q["id"])
            if g:
                score += {"correct": 1, "partial": 0.5}.get(g["verdict"], 0)
                if g["verdict"] != "correct":
                    missed.append(q["id"])
            elif st.session_state.get(f"self_{rnd}_{q['id']}"):
                score += 1
            else:
                missed.append(q["id"])

    total = len(questions)
    pct = 100 * score / total if total else 0
    st.subheader(f"Score: {score:g} / {total} ({pct:.0f}%)")
    st.progress(pct / 100)

    if short and not grades:
        st.caption("Short answers: tick the ones you got right below, or let Claude grade them.")
        key = api_key()
        if key and st.button("🤖 Grade my short answers with AI"):
            items = [{"id": q["id"], "question": q["question"], "model_answer": q["model_answer"],
                      "student_answer": st.session_state.get(f"ans_{rnd}_{q['id']}", "") or "(no answer)"}
                     for q in short]
            try:
                with st.spinner("Grading…"):
                    st.session_state.ai_grades = grade_short_answers(key, items)
                st.rerun()
            except GenerationError as e:
                st.error(str(e))

    for i, q in enumerate(questions, 1):
        a = st.session_state.get(f"ans_{rnd}_{q['id']}")
        with st.container(border=True):
            st.markdown(f"**Q{i}. {q['question']}**")
            if q["options"]:
                for j, o in enumerate(q["options"]):
                    if j == q["correct_index"]:
                        st.markdown(f"<span class='correct'>✔ {LETTERS[j]}. {html.escape(o)}</span>", unsafe_allow_html=True)
                    elif j == a:
                        st.markdown(f"<span class='wrong'>✘ {LETTERS[j]}. {html.escape(o)}</span> (your answer)", unsafe_allow_html=True)
                    else:
                        st.markdown(f"{LETTERS[j]}. {html.escape(o)}")
                if a is None:
                    st.caption("Not answered")
            else:
                st.markdown(f"*Your answer:* {a or '_(blank)_'}")
                st.markdown(f"*Model answer:* {q['model_answer']}")
                g = grades.get(q["id"])
                if g:
                    icon = {"correct": "✅", "partial": "🟡", "incorrect": "❌"}[g["verdict"]]
                    st.markdown(f"{icon} **{g['verdict'].title()}** — {g['feedback']}")
                else:
                    st.checkbox("I got this right", key=f"self_{rnd}_{q['id']}")
            st.info(q["explanation"], icon="💡")

    c1, c2, c3 = st.columns(3)
    if c1.button("💾 Save score", disabled=st.session_state.get(f"saved_{rnd}", False)):
        deck["history"].append({"when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "score": score, "total": total, "pct": pct})
        st.session_state[f"saved_{rnd}"] = True
        persist()
        st.toast("Score saved")
        st.rerun()
    if c2.button("🔁 Retry missed", disabled=not missed):
        reset_quiz(missed)
        st.rerun()
    if c3.button("🆕 Retake full quiz"):
        reset_quiz()
        st.rerun()


def export_tab(deck: dict) -> None:
    base = "".join(ch if ch.isalnum() else "_" for ch in deck.get("title", "deck"))[:50] or "deck"
    st.write("Download this deck to study elsewhere or share it.")
    c1, c2 = st.columns(2)
    c1.download_button("Anki import file (.txt)", exporters.to_anki_tsv(deck), f"{base}_anki.txt",
                       help="In Anki: File → Import, choose this file.", width="stretch")
    c2.download_button("Flashcards (.csv)", exporters.flashcards_csv(deck), f"{base}_flashcards.csv",
                       width="stretch")
    c1.download_button("Quiz (.csv)", exporters.quiz_csv(deck), f"{base}_quiz.csv", width="stretch")
    c2.download_button("Study guide (.md)", exporters.to_markdown(deck), f"{base}.md", width="stretch")
    c1.download_button("Printable quiz (.html)", exporters.to_printable_html(deck), f"{base}_quiz.html",
                       mime="text/html", help="Open in a browser and print / save as PDF.", width="stretch")
    c2.download_button("Full deck (.json)", exporters.to_json(deck), f"{base}.json",
                       mime="application/json", width="stretch")

    st.divider()
    st.subheader("Import a deck")
    up = st.file_uploader("DocuQuiz deck (.json)", type=["json"], key="import_json")
    if up is not None and st.button("Import"):
        try:
            imported = json.loads(up.getvalue().decode("utf-8"))
            assert isinstance(imported.get("flashcards"), list) and isinstance(imported.get("quiz"), list)
        except Exception:
            st.error("That file isn't a DocuQuiz deck.")
            return
        import uuid
        imported.setdefault("meta", {})
        imported["meta"].pop("sample", None)
        imported["meta"]["id"] = uuid.uuid4().hex[:12]
        imported["meta"].setdefault("created", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        for item in imported["flashcards"] + imported["quiz"]:
            item.setdefault("id", uuid.uuid4().hex[:10])
        set_deck(imported)
        persist()
        st.rerun()


def deck_view(deck: dict) -> None:
    st.header(deck.get("title", "Study deck"))
    if deck.get("meta", {}).get("sample"):
        st.caption("Sample deck — progress isn't saved. Generate your own from the ➕ New deck button.")
    t1, t2, t3, t4 = st.tabs(["📋 Overview", "🃏 Flashcards", "📝 Quiz", "⬇ Export"])
    with t1:
        overview_tab(deck)
    with t2:
        flashcards_tab(deck)
    with t3:
        quiz_tab(deck)
    with t4:
        export_tab(deck)


if st.session_state.get("deck"):
    deck_view(st.session_state.deck)
else:
    create_view()
