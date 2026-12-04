from datetime import date

import httpx

import pytest

from pv_agents.tools.faers import (
    event_clause,
    get_co_reported_drugs,
    get_faers_counts,
    resolve_event_term,
    to_faers_term,
)

DRUG = 'patient.drug.openfda.substance_name:"dapagliflozin"'
EVENT = 'patient.reaction.reactionmeddrapt:"fournier s gangrene"'


def openfda(totals: dict[str | None, int], counts: list[dict] | None = None):
    """Fake openFDA: answers each search with a fixed total, 404 when unknown."""

    def handler(request):
        params = request.url.params
        if "count" in params:
            return httpx.Response(200, json={"results": counts or []})
        total = totals.get(params.get("search"))
        if total is None:
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        return httpx.Response(200, json={"meta": {"results": {"total": total}}, "results": [{}]})

    return handler


def test_to_faers_term_matches_faers_spelling():
    assert to_faers_term("Fournier's gangrene") == "FOURNIER^S GANGRENE"
    assert to_faers_term("Fournier’s  gangrene ") == "FOURNIER^S GANGRENE"
    assert to_faers_term('bad "quote" term') == "BAD QUOTE TERM"


def test_event_clause_avoids_caret_which_openfda_rejects():
    assert event_clause("FOURNIER^S GANGRENE") == 'patient.reaction.reactionmeddrapt:"fournier s gangrene"'
    assert event_clause("PANCREATITIS") == 'patient.reaction.reactionmeddrapt.exact:"PANCREATITIS"'


def test_counts_build_the_2x2_table(make_client):
    handler = openfda({
        None: 1_000_000,
        DRUG: 5_000,
        EVENT: 300,
        f"{DRUG} AND {EVENT}": 40,
    })
    result = get_faers_counts("Dapagliflozin", "Fournier's gangrene", client=make_client(handler))
    t = result.table
    assert (t.a, t.b, t.c, t.d) == (40, 4_960, 260, 994_740)
    assert t.n == 1_000_000
    assert result.evidence_id == "faers-dapagliflozin-fournier-s-gangrene"
    assert result.event_term == "FOURNIER^S GANGRENE"


def test_zero_co_reports_gives_a_zero(make_client):
    handler = openfda({None: 1_000, DRUG: 50, EVENT: 10})  # the AND search 404s
    result = get_faers_counts("dapagliflozin", "Fournier's gangrene", client=make_client(handler))
    assert result.table.a == 0
    assert result.table.b == 50


def test_date_and_sex_filters_apply_to_every_count(make_client):
    searches = []

    def handler(request):
        searches.append(request.url.params.get("search"))
        return httpx.Response(200, json={"meta": {"results": {"total": 10}}, "results": [{}]})

    result = get_faers_counts(
        "dapagliflozin", "Fournier's gangrene",
        date_from=date(2013, 1, 1), date_to=date(2024, 12, 31), sex="male",
        client=make_client(handler),
    )
    assert len(searches) == 4
    for s in searches:
        assert s.startswith("receivedate:[20130101 TO 20241231] AND patient.patientsex:1")
    assert result.evidence_id.endswith("-male")


def test_resolve_event_term_finds_exact_term_and_candidates(make_client):
    handler = openfda(
        {EVENT: 2491},
        counts=[
            {"term": "FOURNIER^S GANGRENE", "count": 2491},
            {"term": "SEPSIS", "count": 308},
        ],
    )
    r = resolve_event_term("Fournier's gangrene", client=make_client(handler))
    assert r.term == "FOURNIER^S GANGRENE"
    assert r.reports == 2491
    # SEPSIS appears on the same reports but does not contain the typed words
    assert [c.term for c in r.candidates] == ["FOURNIER^S GANGRENE"]


def test_resolve_event_term_returns_none_when_no_exact_match(make_client):
    handler = openfda({}, counts=[{"term": "DIABETIC KETOACIDOSIS", "count": 900}])
    r = resolve_event_term("ketoacidosis diabetic", client=make_client(handler))
    assert r.term is None
    assert r.candidates[0].term == "DIABETIC KETOACIDOSIS"


def test_excluded_drugs_are_left_out_of_every_count(make_client):
    searches = []

    def handler(request):
        searches.append(request.url.params.get("search"))
        return httpx.Response(200, json={"meta": {"results": {"total": 10}}, "results": [{}]})

    result = get_faers_counts("atorvastatin", "Fournier's gangrene", exclude_drugs=["Empagliflozin", "dapagliflozin"],
                              client=make_client(handler))
    expected = ('NOT (patient.drug.openfda.substance_name:"dapagliflozin" OR '
                'patient.drug.openfda.substance_name:"empagliflozin")')
    assert len(searches) == 4 and all(s.startswith(expected) for s in searches)
    assert result.excluded_drugs == ["dapagliflozin", "empagliflozin"]
    assert result.evidence_id == "faers-atorvastatin-fournier-s-gangrene-excl-dapagliflozin-empagliflozin"


def test_cannot_exclude_the_drug_being_assessed(make_client):
    with pytest.raises(ValueError, match="drug being assessed"):
        get_faers_counts("atorvastatin", "X", exclude_drugs=["Atorvastatin"], client=make_client(lambda r: None))


def test_co_reported_drugs_skip_the_drug_itself(make_client):
    both = 'patient.drug.openfda.substance_name:"atorvastatin" AND ' + EVENT
    handler = openfda({both: 88}, counts=[
        {"term": "ATORVASTATIN CALCIUM TRIHYDRATE", "count": 88},
        {"term": "EMPAGLIFLOZIN", "count": 58},
        {"term": "ATORVASTATIN", "count": 27},
        {"term": "METFORMIN HYDROCHLORIDE", "count": 51},
    ])
    result = get_co_reported_drugs("Atorvastatin", "Fournier's gangrene", top_n=5, client=make_client(handler))
    assert result.reports_with_both == 88
    assert [(d.name, d.reports) for d in result.drugs] == [("EMPAGLIFLOZIN", 58), ("METFORMIN HYDROCHLORIDE", 51)]
    assert result.drugs[0].share == pytest.approx(58 / 88, abs=1e-4)
    assert result.evidence_id == "faers-coreported-atorvastatin-fournier-s-gangrene"


def test_co_reported_drugs_with_no_reports(make_client):
    result = get_co_reported_drugs("atorvastatin", "Fournier's gangrene", client=make_client(openfda({})))
    assert result.reports_with_both == 0 and result.drugs == []
