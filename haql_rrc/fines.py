"""Fine-exposure estimation for the RRC filing layer.

The RRC calendar produces a deadline; this module produces the *cost of
missing it*. Texas penalties are set by the Commission on a case-by-case
basis, so haql-rrc never asserts a dollar figure on its own: the operator
supplies the exposure per finding through ``--fine-rate`` (or leaves the
default, in which case the report prints exposure as "unquantified").

The output is deliberately conservative:

* it never sums dollars the operator did not assert;
* it reports per-rule exposure so a fixable rule is visible separately from
  an unavoidable one;
* an overdue filing shows the same per-finding exposure as a pending one —
  the rate is per finding, and the deadline count is shown beside it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from haql_qc.schema import Issue

# The only rules on this list are state- or operator-set and explicitly
# asserted through the CLI. The map exists so a --fine-rate applies to the
# *filing layer only* — embedding-point QC findings are data-quality notes, not
# penalties, and must not be given a price tag by implication.
FILING_RULES = frozenset({
    "RRC001_MISSING_OPERATOR",
    "RRC002_OPERATOR_MISMATCH",
    "RRC003_OIL_UNPARSEABLE_OR_UNKNOWN_CODE",
    "RRC004_GAS_UNPARSEABLE_OR_UNKNOWN_CODE",
    "RRC007_VOLUME_WITHOUT_CODE",
    "RRC008_FLARE_REMARK_MISSING",
    "RRC009_DISTRICT_MISSING",
    "RRC010_DISTRICT_OUT_OF_RANGE",
})

SEVERITY_WEIGHT = {"critical": 1.0, "high": 1.0, "medium": 0.5,
                   "low": 0.25, "info": 0.0}


@dataclass(frozen=True)
class FineExposure:
    rule_id: str
    count: int
    rate_per_finding: float
    amount: float

    @property
    def quantified(self) -> bool:
        return self.rate_per_finding > 0


def estimate_exposure(
    issues: list[Issue],
    *,
    fine_rate: float = 0.0,
    rules: frozenset[str] = FILING_RULES,
) -> list[FineExposure]:
    """Per-rule exposure from the run's issues.

    ``fine_rate`` is per unweighted finding on the filing layer. The rate is a
    single number on purpose: an operator betting one number, not a ledger.
    Severity weighting is applied so a medium finding costs half a high one,
    but the *rate asserted is the rate shown* — nothing is invented.
    """
    counts: Counter[str] = Counter()
    by_rule: "defaultdict[str, float]" = defaultdict(float)
    for issue in issues:
        if issue.rule_id not in rules:
            continue
        counts[issue.rule_id] += 1
        by_rule[issue.rule_id] += SEVERITY_WEIGHT.get(issue.severity.value, 0.0)

    out = []
    for rule_id in sorted(set(counts)):
        weight: float = by_rule[rule_id]
        amount = weight * fine_rate if fine_rate else 0.0
        out.append(FineExposure(
            rule_id=rule_id,
            count=counts[rule_id],
            rate_per_finding=fine_rate,
            amount=amount,
        ))
    return out


def total_exposure(exposures: list[FineExposure]) -> float:
    return sum(e.amount for e in exposures)


def format_exposure(exposures: list[FineExposure], *, currency: str = "$") -> str:
    """Single-line summary for the CLI run footer."""
    if not exposures:
        return "fines: no filing-layer findings to quantify"
    quantified = [e for e in exposures if e.quantified]
    if not quantified:
        return (f"fines: {len(exposures)} filing rule(s) with findings; "
                "quantify with --fine-rate (no dollar amounts asserted)")
    top = max(quantified, key=lambda e: e.amount)
    total = total_exposure(quantified)
    return (f"fines: ~{currency}{total:,.2f} exposure across "
            f"{len(quantified)} rule(s); top {top.rule_id} "
            f"~{currency}{top.amount:,.2f} "
            f"(@ {currency}{top.rate_per_finding:,.2f}/finding, operator-supplied)")