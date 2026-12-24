"""Save / load decks and study progress as JSON files on disk (decks/ folder)."""
from __future__ import annotations

import json
import re
from pathlib import Path

DECKS_DIR = Path(__file__).resolve().parent.parent / "decks"


def _path_for(deck_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", deck_id)
    return DECKS_DIR / f"{safe}.json"


def save_deck(deck: dict) -> Path:
    DECKS_DIR.mkdir(parents=True, exist_ok=True)
    path = _path_for(deck["meta"]["id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(deck, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def list_decks() -> list[dict]:
    """Return [{id, title, source, created, cards, questions}] newest first."""
    if not DECKS_DIR.exists():
        return []
    out = []
    for p in DECKS_DIR.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            m = d.get("meta", {})
            out.append({
                "id": m.get("id", p.stem),
                "title": d.get("title", p.stem),
                "source": m.get("source", ""),
                "created": m.get("created", ""),
                "cards": len(d.get("flashcards", [])),
                "questions": len(d.get("quiz", [])),
            })
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda x: x["created"], reverse=True)


def load_deck(deck_id: str) -> dict | None:
    p = _path_for(deck_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def delete_deck(deck_id: str) -> None:
    p = _path_for(deck_id)
    if p.exists():
        p.unlink()
