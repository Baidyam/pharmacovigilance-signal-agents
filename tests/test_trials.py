import httpx
import pytest

from pv_agents.tools.trials import get_trial_adverse_events, search_trials

SEARCH = {
    "totalCount": 127,
    "studies": [
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT01730534", "briefTitle": "DECLARE-TIMI 58"},
                "statusModule": {"overallStatus": "COMPLETED", "startDateStruct": {"date": "2013-04"}},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "AstraZeneca"}},
                "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
                "designModule": {"phases": ["PHASE3"], "enrollmentInfo": {"count": 17160}},
                "armsInterventionsModule": {"interventions": [{"name": "Dapagliflozin"}, {"name": "Placebo"}]},
            },
            "hasResults": True,
        }
    ],
}

DETAIL = {
    "protocolSection": {"identificationModule": {"nctId": "NCT01730534", "briefTitle": "DECLARE-TIMI 58"}},
    "hasResults": True,
    "resultsSection": {
        "adverseEventsModule": {
            "frequencyThreshold": "5",
            "timeFrame": "Up to 6 years",
            "eventGroups": [
                {"id": "EG000", "title": "Dapa 10 mg", "seriousNumAffected": 2925, "seriousNumAtRisk": 8574,
                 "deathsNumAffected": 529},
                {"id": "EG001", "title": "Placebo", "seriousNumAffected": 3100, "seriousNumAtRisk": 8569},
            ],
            "seriousEvents": [
                {"term": "Necrotising fasciitis", "organSystem": "Infections and infestations",
                 "stats": [{"groupId": "EG000", "numAffected": 4, "numAtRisk": 8574},
                           {"groupId": "EG001", "numAffected": 5, "numAtRisk": 8569}]},
                {"term": "Pneumonia", "organSystem": "Infections and infestations",
                 "stats": [{"groupId": "EG000", "numAffected": 200, "numAtRisk": 8574}]},
            ],
            "otherEvents": [
                {"term": "Diarrhoea", "organSystem": "Gastrointestinal disorders",
                 "stats": [{"groupId": "EG000", "numAffected": 450, "numAtRisk": 8574}]},
            ],
        }
    },
}


def test_search_builds_query_and_parses_summary(make_client):
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json=SEARCH)

    result = search_trials("dapagliflozin", condition="diabetes", max_results=5, client=make_client(handler))
    assert seen["query.intr"] == "dapagliflozin"
    assert seen["query.cond"] == "diabetes"
    assert seen["aggFilters"] == "results:with"
    assert seen["pageSize"] == "5"
    assert result.total_count == 127
    trial = result.trials[0]
    assert trial.evidence_id == "nct-NCT01730534"
    assert trial.phases == ["PHASE3"] and trial.enrollment == 17160
    assert trial.interventions == ["Dapagliflozin", "Placebo"]
    assert trial.has_results


def test_search_can_include_trials_without_results(make_client):
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"studies": []})

    result = search_trials("dapagliflozin", with_results_only=False, client=make_client(handler))
    assert "aggFilters" not in seen
    assert result.trials == [] and result.total_count == 0


def test_adverse_events_per_arm_with_british_spelling(make_client):
    client = make_client(lambda r: httpx.Response(200, json=DETAIL))
    ae = get_trial_adverse_events("nct01730534", terms=["necrotizing fasciitis", "Fournier's gangrene"], client=client)
    assert ae.nct_id == "NCT01730534" and ae.evidence_id == "nct-NCT01730534"
    assert ae.other_events_threshold_pct == 5.0
    assert ae.total_event_terms == 3
    assert [a.title for a in ae.arms] == ["Dapa 10 mg", "Placebo"]
    assert ae.arms[0].deaths == 529 and ae.arms[1].deaths is None
    (row,) = ae.matches
    assert row.term == "Necrotising fasciitis" and row.seriousness == "serious"
    assert [(a.arm, a.affected, a.at_risk) for a in row.arms] == [("Dapa 10 mg", 4, 8574), ("Placebo", 5, 8569)]


def test_other_events_are_searched_too(make_client):
    client = make_client(lambda r: httpx.Response(200, json=DETAIL))
    ae = get_trial_adverse_events("NCT01730534", terms=["diarrhea"], client=client)
    assert [(m.term, m.seriousness) for m in ae.matches] == [("Diarrhoea", "other")]


def test_no_terms_returns_arms_only(make_client):
    client = make_client(lambda r: httpx.Response(200, json=DETAIL))
    ae = get_trial_adverse_events("NCT01730534", client=client)
    assert ae.matches == [] and len(ae.arms) == 2


def test_trial_without_results(make_client):
    body = {"protocolSection": {"identificationModule": {"briefTitle": "Ongoing"}}, "hasResults": False}
    ae = get_trial_adverse_events("NCT00000001", terms=["rash"], client=make_client(lambda r: httpx.Response(200, json=body)))
    assert not ae.has_results and ae.arms == [] and ae.matches == []


def test_unknown_trial_returns_none(make_client):
    client = make_client(lambda r: httpx.Response(404, text="NCT number NCT99999999 not found"))
    assert get_trial_adverse_events("NCT99999999", client=client) is None


@pytest.mark.parametrize("bad", ["NCT123", "12345678", "NCT0173053X", "NCT01730534; DROP"])
def test_invalid_nct_id_is_rejected_before_any_request(make_client, bad):
    def handler(request):
        raise AssertionError("should not be called")

    with pytest.raises(ValueError, match="NCT"):
        get_trial_adverse_events(bad, client=make_client(handler))
