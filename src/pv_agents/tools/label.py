"""Drug label lookup from the openFDA label endpoint.

Answers "is this event already known?" by finding the current label for an
ingredient and searching its safety sections for the event and its synonyms.
"""

from __future__ import annotations

import re

from pv_agents import config
from pv_agents.http import HttpClient, default_client
from pv_agents.schemas import LabelDocument, LabelEvidence, LabelMatch

LABEL_URL = "https://api.fda.gov/drug/label.json"
MIN_INTERVAL = 0.25

# Safety-relevant sections, most prominent first. Older labels use
# "warnings" and "precautions" instead of "warnings_and_cautions".
SAFETY_SECTIONS = [
    "boxed_warning",
    "contraindications",
    "warnings_and_cautions",
    "warnings",
    "precautions",
    "adverse_reactions",
]
SNIPPET_CHARS = 200


def _rank(result: dict, ingredient: str) -> tuple:
    """Prefer the originator's label: single ingredient, NDA, original packager
    (not a repackager), sold under a brand name, then the newest version."""
    openfda = result.get("openfda", {})
    substances = openfda.get("substance_name", [])
    single = len(substances) == 1 and ingredient.upper() in substances[0]
    nda = any(n.startswith("NDA") for n in openfda.get("application_number", []))
    original = True in openfda.get("is_original_packager", [])
    generic_names = {g.upper() for g in openfda.get("generic_name", [])}
    branded = any(b.upper() not in generic_names for b in openfda.get("brand_name", []))
    return (single, nda, original, branded, result.get("effective_time", ""))


def _clean(value: str) -> str:
    return re.sub(r'["\\]', "", value).strip()


def _search(client: HttpClient, search: str) -> list[dict]:
    data = client.get_json(
        "openfda_label",
        LABEL_URL,
        {"search": search, "limit": 100},
        secret_params={"api_key": config.openfda_api_key()},
        min_interval=MIN_INTERVAL,
        not_found_ok=True,
    )
    return (data or {}).get("results", [])


def get_label(ingredient: str, brand: str | None = None, client: HttpClient | None = None) -> LabelDocument | None:
    """Fetch the most relevant current label for an ingredient, or None if there is none.

    Common drugs have hundreds of labels, more than one request returns, so
    the search narrows first: the brand the user named, then NDA (originator)
    labels, then any label.
    """
    client = client or default_client()
    ingredient = _clean(ingredient)
    substance = f'openfda.substance_name:"{ingredient}"'
    searches = [f"{substance} AND openfda.application_number:NDA*", substance]
    if brand and _clean(brand).lower() != ingredient.lower():
        searches.insert(0, f'{substance} AND openfda.brand_name:"{_clean(brand)}"')

    results: list[dict] = []
    for search in searches:
        results = _search(client, search)
        if results:
            break
    if not results:
        return None

    best = max(results, key=lambda r: _rank(r, ingredient))
    openfda = best.get("openfda", {})
    sections = {name: "\n".join(best[name]) for name in SAFETY_SECTIONS if best.get(name)}
    manufacturers = openfda.get("manufacturer_name") or [None]
    return LabelDocument(
        evidence_id=f"label-{best['set_id']}",
        set_id=best["set_id"],
        effective_time=best.get("effective_time"),
        brand_names=openfda.get("brand_name", []),
        generic_names=openfda.get("generic_name", []),
        substance_names=openfda.get("substance_name", []),
        manufacturer=manufacturers[0],
        sections=sections,
    )


def _normalize(text: str) -> str:
    text = text.replace("’", "'").replace("^", "'").lower()
    return re.sub(r"\s+", " ", text)


def _word_pattern(word: str) -> str:
    # "fournier's", "fourniers" and "fournier^s" all match each other
    bare = word.replace("'", "")
    if bare.endswith("s") and len(bare) > 1:
        return re.escape(bare[:-1]) + "'?s"
    return re.escape(bare)


def _term_pattern(term: str) -> re.Pattern:
    # Whole words; spaces and hyphens are interchangeable
    words = re.split(r"[\s\-]+", _normalize(term).strip())
    parts = [_word_pattern(w) for w in words if w]
    return re.compile(r"\b" + r"[\s\-]+".join(parts) + r"\b")


def _snippet(text: str, start: int, end: int) -> str:
    """Text around a match, widened or trimmed so it starts and ends on whole words."""
    left = max(0, start - SNIPPET_CHARS)
    right = min(len(text), end + SNIPPET_CHARS)
    if left > 0:
        left = text.find(" ", left, start) + 1 or left
    if right < len(text):
        cut = text.rfind(" ", end, right)
        right = cut if cut != -1 else right
    return text[left:right].strip()


def find_event_in_label(label: LabelDocument | None, event: str, synonyms: list[str] | None = None) -> LabelEvidence:
    """Search a label's safety sections for an event and its synonyms.

    Returns every section that mentions the event, with a snippet of the text around it.
    """
    terms = [event] + [s for s in (synonyms or []) if s.strip()]
    if label is None:
        return LabelEvidence(
            evidence_id="label-not-found",
            drug="",
            event=event,
            terms_searched=terms,
            status="label_not_found",
            set_id=None,
            effective_time=None,
            matches=[],
        )

    matches: list[LabelMatch] = []
    for section in SAFETY_SECTIONS:
        text = label.sections.get(section)
        if not text:
            continue
        normalized = _normalize(text)
        for term in terms:
            found = _term_pattern(term).search(normalized)
            if found:
                snippet = _snippet(normalized, found.start(), found.end())
                matches.append(LabelMatch(section=section, term=term, snippet=snippet))
                break  # one match per section is enough

    drug = (label.brand_names or label.generic_names or label.substance_names or [""])[0]
    return LabelEvidence(
        evidence_id=label.evidence_id,
        drug=drug,
        event=event,
        terms_searched=terms,
        status="listed" if matches else "not_listed",
        set_id=label.set_id,
        effective_time=label.effective_time,
        matches=matches,
    )
