import httpx

from pv_agents.schemas import LabelDocument
from pv_agents.tools.label import find_event_in_label, get_label


def label_result(set_id, substances, application, effective, original=True, brand="FARXIGA", **sections):
    openfda = {
        "substance_name": substances,
        "application_number": [application],
        "brand_name": [brand],
        "generic_name": ["DAPAGLIFLOZIN"],
    }
    if original:
        openfda["is_original_packager"] = [True]
    return {"set_id": set_id, "effective_time": effective, "openfda": openfda, **{k: [v] for k, v in sections.items()}}


def test_get_label_prefers_the_originator_label(make_client):
    results = [
        label_result("combo", ["DAPAGLIFLOZIN", "METFORMIN HYDROCHLORIDE"], "NDA1", "20261201"),
        label_result("generic", ["DAPAGLIFLOZIN"], "ANDA9", "20261130", brand="DAPAGLIFLOZIN"),
        label_result("repackager", ["DAPAGLIFLOZIN PROPANEDIOL"], "NDA2", "20261116", original=False),
        label_result("authorized-generic", ["DAPAGLIFLOZIN PROPANEDIOL"], "NDA2", "20260603", brand="DAPAGLIFLOZIN"),
        label_result("old-brand", ["DAPAGLIFLOZIN PROPANEDIOL"], "NDA2", "20240101"),
        label_result("brand", ["DAPAGLIFLOZIN PROPANEDIOL"], "NDA2", "20260603", warnings_and_cautions="text"),
    ]
    client = make_client(lambda r: httpx.Response(200, json={"results": results}))
    label = get_label("dapagliflozin", client=client)
    assert label.set_id == "brand"
    assert label.evidence_id == "label-brand"
    assert label.sections == {"warnings_and_cautions": "text"}


def search_router(by_search: dict[str, list[dict]]):
    """Fake label endpoint: results depend on the search string, 404 otherwise."""

    def handler(request):
        results = by_search.get(request.url.params["search"])
        if not results:
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        return httpx.Response(200, json={"results": results})

    return handler


SUB = 'openfda.substance_name:"atorvastatin"'


def test_brand_hint_is_searched_first(make_client):
    handler = search_router({
        f'{SUB} AND openfda.brand_name:"Lipitor"': [label_result("lipitor", ["ATORVASTATIN CALCIUM"], "NDA1", "20240415")],
        f"{SUB} AND openfda.application_number:NDA*": [label_result("atorvaliq", ["ATORVASTATIN"], "NDA2", "20240427")],
    })
    assert get_label("atorvastatin", brand="Lipitor", client=make_client(handler)).set_id == "lipitor"
    assert get_label("atorvastatin", client=make_client(handler)).set_id == "atorvaliq"


def test_falls_back_to_any_label_when_no_nda(make_client):
    handler = search_router({SUB: [label_result("generic", ["ATORVASTATIN"], "ANDA1", "20240101")]})
    assert get_label("atorvastatin", brand="atorvastatin", client=make_client(handler)).set_id == "generic"


def test_get_label_returns_none_when_no_label(make_client):
    client = make_client(lambda r: httpx.Response(404, json={"error": {"code": "NOT_FOUND"}}))
    assert get_label("notadrug", client=client) is None


LABEL = LabelDocument(
    evidence_id="label-abc",
    set_id="abc",
    effective_time="20260603",
    brand_names=["FARXIGA"],
    generic_names=["dapagliflozin"],
    substance_names=["DAPAGLIFLOZIN PROPANEDIOL"],
    manufacturer="AstraZeneca",
    sections={
        "warnings_and_cautions": "5.6 Necrotizing Fasciitis of the Perineum (Fournier’s Gangrene) "
        "Reports of necrotizing fasciitis of the perineum have been identified in postmarketing surveillance.",
        "adverse_reactions": "Genital mycotic infections and urinary tract infections were reported.",
    },
)


def test_event_listed_with_curly_apostrophe_and_faers_spelling():
    for event in ["Fournier's gangrene", "FOURNIER^S GANGRENE", "fourniers gangrene"]:
        ev = find_event_in_label(LABEL, event)
        assert ev.status == "listed", event
        assert ev.matches[0].section == "warnings_and_cautions"
        assert "fournier" in ev.matches[0].snippet


def test_synonym_match_is_reported():
    ev = find_event_in_label(LABEL, "perineal infection", synonyms=["necrotizing fasciitis"])
    assert ev.status == "listed"
    assert ev.matches[0].term == "necrotizing fasciitis"


def test_event_not_on_label():
    ev = find_event_in_label(LABEL, "pancreatitis")
    assert ev.status == "not_listed"
    assert ev.matches == []
    assert ev.evidence_id == "label-abc"


def test_whole_words_only():
    # "infection" must not match inside a longer, different word
    label = LABEL.model_copy(update={"sections": {"adverse_reactions": "superinfections were rare"}})
    assert find_event_in_label(label, "infection").status == "not_listed"


def test_snippet_starts_and_ends_on_whole_words():
    long_text = ("alpha beta gamma " * 30) + "pancreatitis was reported " + ("delta epsilon zeta " * 30)
    label = LABEL.model_copy(update={"sections": {"adverse_reactions": long_text}})
    snippet = find_event_in_label(label, "pancreatitis").matches[0].snippet
    words = set(long_text.split())
    assert "pancreatitis" in snippet
    assert snippet.split()[0] in words and snippet.split()[-1] in words


def test_no_label_found():
    assert find_event_in_label(None, "pancreatitis").status == "label_not_found"
