"""Checks the statistics against values worked out by hand.

Reference table:   a = 20, b = 980, c = 100, d = 98,900   (N = 100,000)

    PRR = (20 / 1000) / (100 / 99000)      = 19.8 exactly
    ROR = (20 * 98900) / (980 * 100)       = 1,978,000 / 98,000 = 20.18367...

    SE ln(PRR) = sqrt(1/20 - 1/1000 + 1/100 - 1/99000) = 0.242878
    PRR 95% CI = exp(ln 19.8 -/+ 1.96 * 0.242878)      = 12.301 to 31.872

    SE ln(ROR) = sqrt(1/20 + 1/980 + 1/100 + 1/98900)  = 0.247044
    ROR 95% CI = exp(ln 20.18367 -/+ 1.96 * 0.247044)  = 12.437 to 32.756
"""

import math

import pytest
from pydantic import ValidationError

from pv_agents.schemas import Table2x2
from pv_agents.tools.stats import chi_square_yates, compute_disproportionality

REF = Table2x2(a=20, b=980, c=100, d=98_900)


def test_point_estimates_match_hand_calculation():
    r = compute_disproportionality(REF)
    assert r.prr == pytest.approx(19.8, rel=1e-12)
    assert r.ror == pytest.approx(1_978_000 / 98_000, rel=1e-12)


def test_confidence_intervals_match_hand_calculation():
    r = compute_disproportionality(REF)
    assert r.prr_ci95[0] == pytest.approx(12.301, rel=1e-3)
    assert r.prr_ci95[1] == pytest.approx(31.872, rel=1e-3)
    assert r.ror_ci95[0] == pytest.approx(12.437, rel=1e-3)
    assert r.ror_ci95[1] == pytest.approx(32.756, rel=1e-3)


def test_yates_chi_square_matches_expected_count_formula():
    # Independent route: sum over cells of (|observed - expected| - 0.5)^2 / expected
    cells = [(REF.a, REF.a + REF.b, REF.a + REF.c), (REF.b, REF.a + REF.b, REF.b + REF.d),
             (REF.c, REF.c + REF.d, REF.a + REF.c), (REF.d, REF.c + REF.d, REF.b + REF.d)]
    expected_chi2 = sum((abs(o - row * col / REF.n) - 0.5) ** 2 / (row * col / REF.n)
                        for o, row, col in cells)
    chi2, p = chi_square_yates(REF)
    assert chi2 == pytest.approx(expected_chi2, rel=1e-9)
    assert p < 1e-50


def test_chi_square_p_value_at_known_critical_value():
    # 3.841 is the 95th percentile of chi-square with 1 df, so p should be 0.05.
    # Build the p-value from the same formula the module uses.
    assert math.erfc(math.sqrt(3.841458820694124 / 2)) == pytest.approx(0.05, rel=1e-9)


def test_reference_table_is_a_signal():
    r = compute_disproportionality(REF)
    assert r.meets_evans_criteria
    assert r.ror_lower_ci_above_1
    assert not r.continuity_correction
    assert r.notes == []


def test_no_association_gives_ratios_near_one():
    # Event rate is 1% with and without the drug
    r = compute_disproportionality(Table2x2(a=10, b=990, c=990, d=98_010))
    assert r.prr == pytest.approx(1.0)
    assert r.ror == pytest.approx(1.0)
    assert not r.meets_evans_criteria
    assert not r.ror_lower_ci_above_1


def test_zero_cases_returns_undefined_ratios():
    r = compute_disproportionality(Table2x2(a=0, b=500, c=100, d=99_400))
    assert r.prr is None and r.ror is None
    assert r.prr_ci95 is None and r.ror_ci95 is None
    assert not r.meets_evans_criteria
    assert "undefined" in r.notes[0]


def test_fewer_than_three_cases_never_meets_evans_even_with_huge_ratio():
    r = compute_disproportionality(Table2x2(a=2, b=50, c=10, d=999_938))
    assert r.prr > 100
    assert not r.meets_evans_criteria
    assert any("at least 3" in n for n in r.notes)


def test_zero_cell_applies_continuity_correction():
    # Every report of the event involves the drug, so c = 0 and ROR would divide by zero
    r = compute_disproportionality(Table2x2(a=5, b=995, c=0, d=99_000))
    assert r.continuity_correction
    assert r.ror is not None and math.isfinite(r.ror)
    assert any("0.5" in n for n in r.notes)


def test_chi_square_undefined_when_a_margin_is_zero():
    assert chi_square_yates(Table2x2(a=0, b=0, c=10, d=90)) is None


def test_negative_counts_are_rejected():
    with pytest.raises(ValidationError):
        Table2x2(a=-1, b=1, c=1, d=1)
