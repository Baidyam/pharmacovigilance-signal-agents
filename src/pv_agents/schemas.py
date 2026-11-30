"""Typed objects that tools return and agents pass to each other.

Every piece of evidence carries an ``evidence_id``. Claims in the final
assessment must cite these IDs, so citations can be checked in code instead of
trusting a model's word.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# --- Query ------------------------------------------------------------------


class DrugEventQuery(BaseModel):
    """The question the system answers: is there a signal for this drug and event?"""

    drug: str = Field(min_length=1, description="Drug name as the user typed it (brand or generic)")
    event: str = Field(min_length=1, description="Adverse event, ideally a MedDRA Preferred Term")
    date_from: date | None = Field(default=None, description="Earliest FAERS receive date to include")
    date_to: date | None = Field(default=None, description="Latest FAERS receive date to include")


# --- Drug normalization (RxNorm) --------------------------------------------


class DrugNormalization(BaseModel):
    """A drug name resolved to its active ingredient(s) through RxNorm."""

    query: str
    rxcui: str | None = Field(description="RxNorm concept ID of the matched name")
    matched_name: str | None
    ingredients: list[str] = Field(description="Ingredient names, lower case, e.g. ['dapagliflozin']")
    ingredient_rxcuis: list[str]
    method: Literal["exact", "normalized", "approximate", "not_found"]


# --- FAERS ------------------------------------------------------------------


class TermCount(BaseModel):
    term: str
    reports: int


class EventTermResolution(BaseModel):
    """An adverse event, as the user wrote it, matched to the exact term stored in FAERS.

    FAERS stores MedDRA terms in upper case with ``^`` for apostrophes, for
    example ``FOURNIER^S GANGRENE``.
    """

    query: str
    term: str | None = Field(description="Exact FAERS term, or None when nothing matched exactly")
    reports: int
    candidates: list[TermCount] = Field(description="Related stored terms, most reported first")


class Table2x2(BaseModel):
    """FAERS report counts for one drug-event pair.

    ``a`` reports with the drug and the event, ``b`` the drug with other events,
    ``c`` the event with other drugs, ``d`` neither.
    """

    a: int = Field(ge=0)
    b: int = Field(ge=0)
    c: int = Field(ge=0)
    d: int = Field(ge=0)

    @property
    def n(self) -> int:
        return self.a + self.b + self.c + self.d


class FaersCounts(BaseModel):
    """The 2x2 table for a drug-event pair, with enough detail to reproduce it."""

    evidence_id: str
    substance: str = Field(description="Ingredient searched in openfda.substance_name")
    event_term: str = Field(description="Exact MedDRA Preferred Term as stored in FAERS")
    date_from: date | None
    date_to: date | None
    total_reports: int
    drug_reports: int
    event_reports: int
    table: Table2x2
    searches: dict[str, str] = Field(description="openFDA search string used for each count")


class DisproportionalityResult(BaseModel):
    """PRR, ROR and chi-square for a 2x2 table, computed in code, never by a model."""

    table: Table2x2
    prr: float | None
    prr_ci95: tuple[float, float] | None
    ror: float | None
    ror_ci95: tuple[float, float] | None
    chi_square_yates: float | None
    chi_square_p: float | None
    continuity_correction: bool = Field(
        description="True when 0.5 was added to every cell because one was zero"
    )
    meets_evans_criteria: bool = Field(description="PRR >= 2, chi-square >= 4 and at least 3 cases")
    ror_lower_ci_above_1: bool
    notes: list[str] = Field(default_factory=list)


# --- Drug label ---------------------------------------------------------------


class LabelDocument(BaseModel):
    """One structured product label (SPL) from openFDA, reduced to the sections we use."""

    evidence_id: str
    set_id: str
    effective_time: str | None = Field(description="Label version date, YYYYMMDD")
    brand_names: list[str]
    generic_names: list[str]
    substance_names: list[str]
    manufacturer: str | None
    sections: dict[str, str] = Field(description="Section name to its full text")


class LabelMatch(BaseModel):
    section: str
    term: str = Field(description="The search term that matched")
    snippet: str = Field(description="Label text around the match")


class LabelEvidence(BaseModel):
    """Whether an event appears on a drug's label, and where."""

    evidence_id: str
    drug: str
    event: str
    terms_searched: list[str]
    status: Literal["listed", "not_listed", "label_not_found"]
    set_id: str | None
    effective_time: str | None
    matches: list[LabelMatch]


# --- Literature ----------------------------------------------------------------


class PubMedSearch(BaseModel):
    query: str
    total_count: int
    pmids: list[str]


class Paper(BaseModel):
    pmid: str
    title: str
    abstract: str
    journal: str | None
    year: int | None
    publication_types: list[str]
    doi: str | None

    @property
    def evidence_id(self) -> str:
        return f"pmid-{self.pmid}"


# --- Assessment ------------------------------------------------------------------

Classification = Literal["known_signal", "possible_new_signal", "no_signal", "insufficient_evidence"]


class Claim(BaseModel):
    """One statement in the report. It must cite at least one piece of evidence."""

    id: str
    text: str
    evidence_ids: list[str] = Field(min_length=1)


class Assessment(BaseModel):
    """The final, machine-readable answer the evaluation scores."""

    drug: str
    event: str
    classification: Classification
    label_status: Literal["listed", "not_listed", "unknown"]
    claims: list[Claim]
    limitations: list[str]
    recommended_next_step: str

    @field_validator("claims")
    @classmethod
    def claim_ids_unique(cls, claims: list[Claim]) -> list[Claim]:
        ids = [c.id for c in claims]
        if len(ids) != len(set(ids)):
            raise ValueError("claim ids must be unique")
        return claims

    def uncited_evidence_ids(self, known_ids: set[str]) -> dict[str, list[str]]:
        """Return, for each claim, the cited IDs that are not in the evidence store."""
        missing = {}
        for claim in self.claims:
            unknown = [eid for eid in claim.evidence_ids if eid not in known_ids]
            if unknown:
                missing[claim.id] = unknown
        return missing
