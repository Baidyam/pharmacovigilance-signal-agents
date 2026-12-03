"""Matching adverse event terms in free text, shared by the label and trials tools.

Event names are written many ways across sources:
  * apostrophes: "Fournier's", "Fourniers", FAERS "FOURNIER^S"
  * British and US spelling: "necrotising" / "necrotizing", "diarrhoea" / "diarrhea",
    "haemorrhage" / "hemorrhage" (MedDRA in trial results uses British spelling)
  * spaces or hyphens between words
A term matches only whole words, so "infection" does not match "superinfections".
"""

from __future__ import annotations

import re

SNIPPET_CHARS = 200


def normalize_text(text: str) -> str:
    """Lower case, straight apostrophes, single spaces."""
    text = text.replace("’", "'").replace("^", "'").lower()
    return re.sub(r"\s+", " ", text)


def _canonical(word: str) -> str:
    # British to US: haem -> hem, diarrhoea -> diarrhea, necrotising -> necrotizing
    word = re.sub(r"[ao]e", "e", word)
    return re.sub(r"i[sz](?=[aei])", "iz", word)


def _word_pattern(word: str) -> str:
    bare = word.replace("'", "")
    plural = bare.endswith("s") and len(bare) > 1
    stem = _canonical(bare[:-1] if plural else bare)
    # Letters are never escaped, so the substitutions below only touch letters
    pattern = re.escape(stem).replace("e", "[ao]?e").replace("iz", "i[sz]")
    return pattern + ("'?s" if plural else "")


def term_pattern(term: str) -> re.Pattern:
    """A regex that finds ``term`` as whole words, tolerant of the variants above."""
    words = re.split(r"[\s\-]+", normalize_text(term).strip())
    parts = [_word_pattern(w) for w in words if w]
    return re.compile(r"\b" + r"[\s\-]+".join(parts) + r"\b")


def matches_any(text: str, terms: list[str]) -> str | None:
    """Return the first term found in ``text``, or None."""
    normalized = normalize_text(text)
    for term in terms:
        if term_pattern(term).search(normalized):
            return term
    return None


def snippet(text: str, start: int, end: int, chars: int = SNIPPET_CHARS) -> str:
    """Text around a match, trimmed so it starts and ends on whole words."""
    left = max(0, start - chars)
    right = min(len(text), end + chars)
    if left > 0:
        left = text.find(" ", left, start) + 1 or left
    if right < len(text):
        cut = text.rfind(" ", end, right)
        right = cut if cut != -1 else right
    return text[left:right].strip()
