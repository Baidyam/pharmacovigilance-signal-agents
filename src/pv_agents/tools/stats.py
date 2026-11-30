"""Disproportionality statistics for a FAERS 2x2 table.

Pure functions with no network or model calls, so they can be checked by hand.

    Table layout          event    other events
    drug                    a           b
    other drugs             c           d

    PRR = [a / (a + b)] / [c / (c + d)]
    ROR = (a * d) / (b * c)

95% confidence intervals use the log-normal approximation. Screening follows
Evans et al. (2001): PRR >= 2, chi-square >= 4 and at least 3 cases.
"""

from __future__ import annotations

import math

from pv_agents.schemas import DisproportionalityResult, Table2x2

Z_95 = 1.959963984540054
MIN_CASES = 3
EVANS_PRR = 2.0
EVANS_CHI_SQUARE = 4.0


def _log_ci(estimate: float, se_log: float) -> tuple[float, float]:
    log_est = math.log(estimate)
    return (math.exp(log_est - Z_95 * se_log), math.exp(log_est + Z_95 * se_log))


def chi_square_yates(table: Table2x2) -> tuple[float, float] | None:
    """Yates-corrected chi-square (1 degree of freedom) and its p-value.

    Returns None when a row or column total is zero, because the test is undefined.
    """
    a, b, c, d = table.a, table.b, table.c, table.d
    n = table.n
    margins = (a + b) * (c + d) * (a + c) * (b + d)
    if margins == 0:
        return None
    correction = max(0.0, abs(a * d - b * c) - n / 2)
    chi2 = n * correction**2 / margins
    # Survival function of chi-square with 1 df: P(X > x) = erfc(sqrt(x / 2))
    p = math.erfc(math.sqrt(chi2 / 2))
    return chi2, p


def compute_disproportionality(table: Table2x2) -> DisproportionalityResult:
    """Compute PRR, ROR, their 95% CIs and the Yates chi-square for one table."""
    notes: list[str] = []
    chi = chi_square_yates(table)
    chi2, chi_p = chi if chi else (None, None)

    if table.a == 0:
        notes.append("No reports of this drug-event pair, so PRR and ROR are undefined.")
        return DisproportionalityResult(
            table=table,
            prr=None,
            prr_ci95=None,
            ror=None,
            ror_ci95=None,
            chi_square_yates=chi2,
            chi_square_p=chi_p,
            continuity_correction=False,
            meets_evans_criteria=False,
            ror_lower_ci_above_1=False,
            notes=notes,
        )

    a, b, c, d = (float(x) for x in (table.a, table.b, table.c, table.d))
    corrected = 0 in (table.b, table.c, table.d)
    if corrected:
        a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5
        notes.append("A cell was zero, so 0.5 was added to every cell (Haldane-Anscombe correction).")

    prr = (a / (a + b)) / (c / (c + d))
    prr_se = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    ror = (a * d) / (b * c)
    ror_se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    prr_ci = _log_ci(prr, prr_se)
    ror_ci = _log_ci(ror, ror_se)

    if table.a < MIN_CASES:
        notes.append(f"Only {table.a} report(s); at least {MIN_CASES} are needed to screen for a signal.")

    meets_evans = (
        table.a >= MIN_CASES
        and prr >= EVANS_PRR
        and chi2 is not None
        and chi2 >= EVANS_CHI_SQUARE
    )

    return DisproportionalityResult(
        table=table,
        prr=prr,
        prr_ci95=prr_ci,
        ror=ror,
        ror_ci95=ror_ci,
        chi_square_yates=chi2,
        chi_square_p=chi_p,
        continuity_correction=corrected,
        meets_evans_criteria=meets_evans,
        ror_lower_ci_above_1=ror_ci[0] > 1,
        notes=notes,
    )
