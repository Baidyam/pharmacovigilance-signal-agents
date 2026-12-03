"""Clinical trial registrations and posted results from the ClinicalTrials.gov API (v2).

Trials add what FAERS cannot: a comparator arm (often placebo) and a known
number of participants at risk. Two limits the agents must state:
  * Only trials with posted results have adverse event tables.
  * Non-serious ("other") events are listed only above a frequency threshold,
    often 5%, so a missing term does not mean nobody had it.
"""

from __future__ import annotations

import re

from pv_agents.http import HttpClient, default_client
from pv_agents.schemas import ArmCount, TrialAdverseEvents, TrialArm, TrialEventRow, TrialSearch, TrialSummary
from pv_agents.tools.text import matches_any

STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"
MIN_INTERVAL = 1.2  # ClinicalTrials.gov asks for about 50 requests per minute
NCT_PATTERN = re.compile(r"^NCT\d{8}$")
SUMMARY_FIELDS = ",".join([
    "NCTId", "BriefTitle", "OverallStatus", "Phase", "EnrollmentCount", "HasResults",
    "StartDate", "CompletionDate", "LeadSponsorName", "Condition", "InterventionName",
])


def _get(client: HttpClient, url: str, params: dict, not_found_ok: bool = False) -> dict | None:
    return client.get_json("ctgov", url, params, min_interval=MIN_INTERVAL, not_found_ok=not_found_ok)


def _summary(study: dict) -> TrialSummary:
    protocol = study.get("protocolSection", {})
    ident = protocol.get("identificationModule", {})
    status = protocol.get("statusModule", {})
    design = protocol.get("designModule", {})
    nct_id = ident["nctId"]
    return TrialSummary(
        evidence_id=f"nct-{nct_id}",
        nct_id=nct_id,
        title=ident.get("briefTitle", ""),
        status=status.get("overallStatus"),
        phases=design.get("phases", []),
        enrollment=design.get("enrollmentInfo", {}).get("count"),
        has_results=bool(study.get("hasResults")),
        start_date=status.get("startDateStruct", {}).get("date"),
        completion_date=status.get("completionDateStruct", {}).get("date"),
        sponsor=protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
        conditions=protocol.get("conditionsModule", {}).get("conditions", []),
        interventions=[i["name"] for i in protocol.get("armsInterventionsModule", {}).get("interventions", [])],
    )


def search_trials(
    intervention: str,
    condition: str | None = None,
    with_results_only: bool = True,
    max_results: int = 20,
    client: HttpClient | None = None,
) -> TrialSearch:
    """Find trials that test a drug, largest enrollment first.

    ``with_results_only`` keeps trials that posted results, the only ones with
    adverse event tables.
    """
    client = client or default_client()
    params: dict = {
        "query.intr": intervention.strip(),
        "fields": SUMMARY_FIELDS,
        "pageSize": max(1, min(max_results, 100)),
        "countTotal": "true",
        "sort": "EnrollmentCount:desc",
    }
    if condition:
        params["query.cond"] = condition.strip()
    if with_results_only:
        params["aggFilters"] = "results:with"

    data = _get(client, STUDIES_URL, params) or {}
    return TrialSearch(
        intervention=intervention,
        condition=condition,
        total_count=int(data.get("totalCount", 0)),
        trials=[_summary(s) for s in data.get("studies", [])],
    )


def _int(value) -> int | None:
    return int(value) if value is not None else None


def get_trial_adverse_events(
    nct_id: str, terms: list[str] | None = None, client: HttpClient | None = None
) -> TrialAdverseEvents | None:
    """Per-arm counts for the adverse events in one trial's posted results.

    ``terms`` are matched against each reported MedDRA term, tolerant of
    apostrophes and British spelling. Returns None when the NCT ID does not exist.
    """
    nct_id = nct_id.strip().upper()
    if not NCT_PATTERN.match(nct_id):
        raise ValueError(f"Not a valid NCT ID: {nct_id!r} (expected NCT followed by 8 digits)")
    client = client or default_client()
    data = _get(
        client,
        f"{STUDIES_URL}/{nct_id}",
        {"fields": "NCTId,BriefTitle,HasResults,AdverseEventsModule"},
        not_found_ok=True,
    )
    if data is None:
        return None

    module = data.get("resultsSection", {}).get("adverseEventsModule", {})
    groups = module.get("eventGroups", [])
    arm_titles = {g["id"]: g.get("title", g["id"]) for g in groups}
    arms = [
        TrialArm(
            group_id=g["id"],
            title=g.get("title", g["id"]),
            serious_affected=_int(g.get("seriousNumAffected")),
            serious_at_risk=_int(g.get("seriousNumAtRisk")),
            deaths=_int(g.get("deathsNumAffected")),
        )
        for g in groups
    ]

    rows = [("serious", e) for e in module.get("seriousEvents", [])] + [
        ("other", e) for e in module.get("otherEvents", [])
    ]
    search = [t for t in (terms or []) if t.strip()]
    matches = []
    for seriousness, event in rows:
        if not search or not matches_any(event.get("term", ""), search):
            continue
        matches.append(
            TrialEventRow(
                term=event["term"],
                organ_system=event.get("organSystem"),
                seriousness=seriousness,
                arms=[
                    ArmCount(
                        group_id=s["groupId"],
                        arm=arm_titles.get(s["groupId"], s["groupId"]),
                        affected=_int(s.get("numAffected")),
                        at_risk=_int(s.get("numAtRisk")),
                    )
                    for s in event.get("stats", [])
                ],
            )
        )

    threshold = module.get("frequencyThreshold")
    title = data.get("protocolSection", {}).get("identificationModule", {}).get("briefTitle", "")
    return TrialAdverseEvents(
        evidence_id=f"nct-{nct_id}",
        nct_id=nct_id,
        title=title,
        has_results=bool(data.get("hasResults")),
        time_frame=module.get("timeFrame"),
        other_events_threshold_pct=float(threshold) if threshold not in (None, "") else None,
        arms=arms,
        terms_searched=search,
        matches=matches,
        total_event_terms=len(rows),
    )
