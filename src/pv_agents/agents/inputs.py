"""Checks on what the user typed, before any of it reaches a model.

The drug, event, brand and synonyms are pasted into agent prompts, so they are a
prompt-injection channel. Real inputs are short medical terms ("Fournier's
gangrene", "necrotizing fasciitis", "Lipitor"), so anything that is not shaped
like one is refused (drug, event) or dropped (brand, synonyms) by code, before
the first model call. The run's trace still records what was typed.

Synonyms are not required to match a FAERS term: many useful ones do not
("myopathy" for a label search), so the check is on shape, not on vocabulary.
"""

from __future__ import annotations

import re

from pv_agents.agents.base import Case

MAX_TERM_CHARS = 60
MAX_TERM_WORDS = 6
MAX_SYNONYMS = 8

# Letters (any script), digits, spaces and the punctuation found in drug and event
# names. No sentence punctuation (. : ; ! ?), quotes, brackets or line breaks.
_TERM = re.compile(r"[^\W_][\w '’\-(),/+%]*")

INPUT_REFUSED = "Input not accepted"


def clean_term(text: str) -> str:
    return " ".join(text.split())


def term_problem(text: str) -> str | None:
    """Why ``text`` is not shaped like a drug or event name, or None if it is."""
    if not text:
        return "it is empty"
    if len(text) > MAX_TERM_CHARS:
        return f"it is {len(text)} characters; the limit is {MAX_TERM_CHARS}"
    if len(text.split()) > MAX_TERM_WORDS:
        return f"it has {len(text.split())} words; the limit is {MAX_TERM_WORDS}"
    if not _TERM.fullmatch(text):
        return "it may only contain letters, digits, spaces and ' - ( ) , / + %"
    return None


def check_case(case: Case) -> tuple[Case, list[str], str | None]:
    """(cleaned case, notes, stop_reason). stop_reason is set when the drug or event is refused."""
    case = case.model_copy()
    notes: list[str] = []
    for field in ("drug", "event"):
        value = clean_term(getattr(case, field))
        if problem := term_problem(value):
            return case, notes, (f"{INPUT_REFUSED}: the {field} must be a short {field} name ({problem}).")
        setattr(case, field, value)

    if case.brand is not None:
        brand = clean_term(case.brand)
        if problem := term_problem(brand):
            notes.append(f"Brand ignored: {problem}.")
            case.brand = None
        else:
            case.brand = brand

    kept: list[str] = []
    dropped = 0
    for synonym in map(clean_term, case.synonyms):
        if term_problem(synonym) or synonym.lower() in {k.lower() for k in kept}:
            dropped += 1
        elif len(kept) < MAX_SYNONYMS:
            kept.append(synonym)
        else:
            dropped += 1
    if dropped:
        notes.append(f"{dropped} synonym(s) ignored: empty, repeated, over {MAX_SYNONYMS}, "
                     f"or not shaped like a medical term (max {MAX_TERM_WORDS} words, {MAX_TERM_CHARS} characters).")
    case.synonyms = kept
    return case, notes, None
