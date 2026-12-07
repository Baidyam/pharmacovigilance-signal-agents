"""FAERS report counts from the openFDA drug event endpoint.

Builds the 2x2 table for a drug-event pair from four report counts:

    N       all reports                   (in the date window)
    n_drug  reports listing the drug
    n_event reports listing the event
    a       reports listing both

    b = n_drug - a      c = n_event - a      d = N - n_drug - n_event + a

Known limitations, which the agents must state:
  * openFDA does not deduplicate reports, so one case can be counted more than once.
  * A report counts for the drug whatever its role (suspect or concomitant);
    openFDA cannot tie a role to one drug within a report.
  * Only reports that openFDA linked to a substance name are found.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Literal

from pv_agents import config
from pv_agents.http import ApiError, HttpClient, default_client
from pv_agents.schemas import CoReportedDrug, CoReportedDrugs, EventTermResolution, FaersCounts, Table2x2, TermCount

EVENT_URL = "https://api.fda.gov/drug/event.json"
MIN_INTERVAL = 0.25  # openFDA allows 240 requests per minute
MAX_COUNT_ROWS = 100  # larger count queries need an API key

DRUG_FIELD = "patient.drug.openfda.substance_name"
EVENT_FIELD = "patient.reaction.reactionmeddrapt"
SEX_CODES = {"male": "1", "female": "2"}


def _secret() -> dict:
    return {"api_key": config.openfda_api_key()}


def _clean(value: str) -> str:
    """Strip characters that would break an openFDA quoted phrase."""
    return re.sub(r'["\\]', "", value).strip()


def to_faers_term(event: str) -> str:
    """Write an event the way FAERS stores it: upper case, ``^`` for apostrophes."""
    text = _clean(event).replace("’", "'").replace("'", "^")
    return re.sub(r"\s+", " ", text).upper()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def event_clause(term: str) -> str:
    """openFDA search clause for one exact FAERS term.

    openFDA rejects ``^`` in an exact search, so a term such as
    ``FOURNIER^S GANGRENE`` falls back to the phrase "fournier s gangrene".
    A phrase can also match a longer term containing it; for the terms checked
    so far the counts are identical.
    """
    if "^" in term:
        return f'{EVENT_FIELD}:"{term.replace("^", " ").lower()}"'
    return f'{EVENT_FIELD}.exact:"{term}"'


MAX_ALSO_TERMS = 5


def _event_group(term: str, also_terms: Sequence[str]) -> tuple[list[str], str]:
    """The event term plus equivalent terms, and one openFDA clause matching any of them.

    FAERS reporters code the same event under different preferred terms
    (MYOCARDIAL INFARCTION and ACUTE MYOCARDIAL INFARCTION). Counting a group of
    equivalent terms, as MedDRA groupings do, avoids missing most reports.
    """
    extra = []
    for t in also_terms:
        ft = to_faers_term(t)
        if ft and ft != term and ft not in extra:
            extra.append(ft)
    if len(extra) > MAX_ALSO_TERMS:
        raise ValueError(f"Give at most {MAX_ALSO_TERMS} also_terms.")
    if not extra:
        return [], event_clause(term)
    return extra, "(" + " OR ".join(event_clause(t) for t in [term, *extra]) + ")"


def _query(client: HttpClient, params: dict) -> dict | None:
    return client.get_json(
        "openfda_event", EVENT_URL, params, secret_params=_secret(), min_interval=MIN_INTERVAL, not_found_ok=True
    )


def _total(client: HttpClient, clauses: list[str]) -> int:
    params: dict = {"limit": 1}
    if clauses:
        params["search"] = " AND ".join(clauses)
    data = _query(client, params)
    return 0 if data is None else int(data["meta"]["results"]["total"])


def _drug_clause(substance: str) -> str:
    # A quoted phrase also matches salt forms ("dapagliflozin propanediol")
    return f'{DRUG_FIELD}:"{_clean(substance).lower()}"'


def _excluded(substance: str, drugs: Sequence[str]) -> list[str]:
    cleaned = sorted({_clean(d).lower() for d in drugs if _clean(d)})
    if substance in cleaned:
        raise ValueError(f"Cannot exclude {substance!r}: it is the drug being assessed.")
    if len(cleaned) > 10:
        raise ValueError("Exclude at most 10 drugs.")
    return cleaned


def resolve_event_term(event: str, client: HttpClient | None = None) -> EventTermResolution:
    """Find the exact FAERS term for an event, with related terms as candidates."""
    client = client or default_client()
    term = to_faers_term(event)
    exact = _total(client, [event_clause(term)])

    words = [w for w in re.findall(r"[A-Za-z0-9]+", event) if len(w) > 1]
    candidates: list[TermCount] = []
    if words:
        data = _query(
            client,
            {
                "search": " AND ".join(f"{EVENT_FIELD}:{w}" for w in words),
                "count": f"{EVENT_FIELD}.exact",
                "limit": MAX_COUNT_ROWS,
            },
        )
        # A count query returns every term on the matching reports; keep the
        # ones that contain all the words the user typed.
        upper = [w.upper() for w in words]
        for row in (data or {}).get("results", []):
            if all(w in row["term"] for w in upper):
                candidates.append(TermCount(term=row["term"], reports=row["count"]))

    return EventTermResolution(query=event, term=term if exact else None, reports=exact, candidates=candidates)


def get_faers_counts(
    substance: str,
    event: str,
    date_from: date | None = None,
    date_to: date | None = None,
    sex: Literal["male", "female"] | None = None,
    exclude_drugs: Sequence[str] = (),
    also_terms: Sequence[str] = (),
    client: HttpClient | None = None,
) -> FaersCounts:
    """Count FAERS reports for a drug-event pair and return the 2x2 table.

    ``substance`` should be an ingredient name from ``normalize_drug``. ``event``
    should be an exact FAERS term from ``resolve_event_term``. ``sex`` restricts
    every count to one sex, for a subgroup check. ``exclude_drugs`` leaves out
    every report that lists any of those drugs, to test whether a co-reported
    drug explains the signal. ``also_terms`` are equivalent FAERS terms counted
    together with ``event`` (a report with any of them counts once).
    """
    client = client or default_client()
    substance = _clean(substance).lower()
    term = to_faers_term(event)
    excluded = _excluded(substance, exclude_drugs)

    base: list[str] = []
    if date_from or date_to:
        start = (date_from or date(1900, 1, 1)).strftime("%Y%m%d")
        end = (date_to or date.today()).strftime("%Y%m%d")
        base.append(f"receivedate:[{start} TO {end}]")
    if sex:
        base.append(f"patient.patientsex:{SEX_CODES[sex]}")
    if excluded:
        base.append("NOT (" + " OR ".join(_drug_clause(x) for x in excluded) + ")")

    drug_clause = _drug_clause(substance)
    extra, ev_clause = _event_group(term, also_terms)

    total = _total(client, base)
    n_drug = _total(client, base + [drug_clause])
    n_event = _total(client, base + [ev_clause])
    a = _total(client, base + [drug_clause, ev_clause])

    b, c, d = n_drug - a, n_event - a, total - n_drug - n_event + a
    if min(b, c, d) < 0:
        raise ApiError(f"Inconsistent openFDA counts: N={total}, drug={n_drug}, event={n_event}, both={a}")

    suffix = (f"-plus-{'-'.join(_slug(x) for x in extra)}" if extra else "") + (f"-{sex}" if sex else "") \
        + (f"-excl-{'-'.join(_slug(x) for x in excluded)}" if excluded else "")
    return FaersCounts(
        evidence_id=f"faers-{_slug(substance)}-{_slug(term)}{suffix}",
        substance=substance,
        event_term=term,
        also_terms=extra,
        date_from=date_from,
        date_to=date_to,
        total_reports=total,
        drug_reports=n_drug,
        event_reports=n_event,
        table=Table2x2(a=a, b=b, c=c, d=d),
        excluded_drugs=excluded,
        searches={
            "total": " AND ".join(base) or "(all reports)",
            "drug": " AND ".join(base + [drug_clause]),
            "event": " AND ".join(base + [ev_clause]),
            "both": " AND ".join(base + [drug_clause, ev_clause]),
        },
    )


def get_co_reported_drugs(
    substance: str, event: str, top_n: int = 10, also_terms: Sequence[str] = (), client: HttpClient | None = None
) -> CoReportedDrugs:
    """The drugs most often listed on reports that have both ``substance`` and ``event``.

    The drug itself and its salt forms are left out. A drug with a high share
    is a candidate confounder: rerun ``get_faers_counts`` with it excluded.
    """
    client = client or default_client()
    substance = _clean(substance).lower()
    term = to_faers_term(event)
    extra, ev_clause = _event_group(term, also_terms)
    search = f"{_drug_clause(substance)} AND {ev_clause}"
    both = _total(client, [search])

    drugs: list[CoReportedDrug] = []
    if both:
        # Ask for extra rows: the drug's own salt forms come back and are dropped
        data = _query(client, {"search": search, "count": f"{DRUG_FIELD}.exact", "limit": min(top_n + 10, MAX_COUNT_ROWS)})
        for row in (data or {}).get("results", []):
            if substance.upper() in row["term"]:
                continue
            drugs.append(CoReportedDrug(name=row["term"], reports=row["count"], share=round(row["count"] / both, 4)))
            if len(drugs) == top_n:
                break

    return CoReportedDrugs(
        evidence_id=f"faers-coreported-{_slug(substance)}-{_slug(term)}"
                    + (f"-plus-{'-'.join(_slug(x) for x in extra)}" if extra else ""),
        substance=substance,
        event_term=term,
        reports_with_both=both,
        drugs=drugs,
        search=search,
    )
