import pytest

from pv_agents.tools.text import matches_any, term_pattern


@pytest.mark.parametrize(
    "term, text",
    [
        ("Fournier's gangrene", "necrotizing fasciitis (fournier’s gangrene)"),
        ("FOURNIER^S GANGRENE", "Fournier's gangrene"),
        ("fourniers gangrene", "Fournier's Gangrene"),
        ("necrotizing fasciitis", "Necrotising fasciitis"),
        ("necrotising fasciitis", "necrotizing fasciitis"),
        ("diarrhea", "Diarrhoea"),
        ("diarrhoea", "diarrhea was common"),
        ("hemorrhage", "Gastrointestinal haemorrhage"),
        ("edema", "Oedema peripheral"),
        ("ketoacidosis", "Diabetic ketoacidosis"),
        ("diabetic ketoacidosis", "diabetic-ketoacidosis"),
    ],
)
def test_variants_match(term, text):
    assert matches_any(text, [term]) == term


@pytest.mark.parametrize(
    "term, text",
    [
        ("infection", "superinfections were rare"),
        ("gangrene", "gangrenous changes"),
        ("rash", "crash"),
        ("ketoacidosis", "acidosis"),
    ],
)
def test_whole_words_only(term, text):
    assert matches_any(text, [term]) is None


def test_first_matching_term_is_returned():
    assert matches_any("Necrotising fasciitis", ["fournier's gangrene", "necrotizing fasciitis"]) == "necrotizing fasciitis"


def test_pattern_is_compiled_regex():
    assert term_pattern("rash").search("skin rash noted")
