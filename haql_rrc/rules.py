"""RRC filing-layer rule engine.

Two layers run over the same Rows:

1. **Foundation layer** — delegated to :func:`haql_qc.rules.run_all`
   (structural checks, numeric parsing, units, ceilings). The RRC tool runs
   these first because a row with an unparseable number is not ready to check
   against a printed form.
2. **Filing layer** — the checks below, which exist only because a Form PR is
   being prepared. They operate on the *mapped* columns of a PR-shaped file:
   the P-5 operator number, the printed disposition code tables, and the
   corrected-report flag.

A rule NEVER edits data; it reports. Corrections, when applied, live in the
output writer and are recorded on the ``Issue`` as ``Correction.APPLIED``.

Rule IDs are permanent. Adding a rule never renumbers an existing one, because
audit logs referencing them are already in other people's hands.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable

from haql_qc.loader import Row
from haql_qc.rules import run_all as qc_run_all
from haql_qc.schema import Issue, Severity

from .domain.dispositions import (
    GAS_DISPOSITION_CODES,
    GAS_LEGACY_NOTES,
    OIL_DISPOSITION_CODES,
)

OIL = "oil"
GAS = "gas"

FLARE_REMARK_TOKENS = ("AR", "AE", "EP", "EX")
"""Printed remark identifiers required when gas disposition code 10 (Flared)
or 11 (Vented) is used."""


@dataclass(frozen=True)
class RRCColumns:
    """Mapping from PR field to the actual column in the input file.

    ``operator`` (P-5 Operator No.), ``district`` (RRC District No.), the two
    disposition columns, and the corrected-report flag are what the filing
    layer needs. Every field is optional: unmapped fields mean the
    corresponding rules are skipped, never guessed.
    """

    operator: str | None = None
    district: str | None = None
    oil_code: str | None = None
    oil_volume: str | None = None
    gas_code: str | None = None
    gas_volume: str | None = None
    remarks: str | None = None
    corrected: str | None = None

    def mapped(self) -> list[str]:
        return [c for c in (
            self.operator, self.district, self.oil_code, self.oil_volume,
            self.gas_code, self.gas_volume, self.remarks, self.corrected,
        ) if c]


RRC_RULES: dict[str, Callable[..., list[Issue]]] = {}
RRC_RULE_META: dict[str, dict] = {}


def rrc_rule(rule_id: str, *, description: str, default_severity: Severity):
    def wrap(fn: Callable[..., list[Issue]]) -> Callable[..., list[Issue]]:
        RRC_RULES[rule_id] = fn
        RRC_RULE_META[rule_id] = {
            "description": description,
            "default_severity": default_severity.value,
        }
        return fn
    return wrap


# ---------------------------------------------------------------- filing rules


@rrc_rule(
    "RRC001_MISSING_OPERATOR",
    description="PR row carries no P-5 operator number",
    default_severity=Severity.HIGH,
)
def rrc001_missing_operator(rows: Iterable[Row], rrc: RRCColumns,
                            production_period: date | None = None) -> list[Issue]:
    col = rrc.operator
    out: list[Issue] = []
    if not col:
        return out
    for r in rows:
        if (r.text(col) or "").strip() == "":
            out.append(Issue(
                rule_id="RRC001_MISSING_OPERATOR",
                well_id=r.well_id,
                date=r.date,
                severity=Severity.HIGH,
                message="row carries no P-5 operator number",
                source_row=r.line,
                column=col,
                observed="",
                expected="non-empty P-5 operator number",
                suggestion="fill the P-5 Operator No. from the operator's "
                            "organization report",
                original_value="",
            ))
    return out


@rrc_rule(
    "RRC002_OPERATOR_MISMATCH",
    description="Multiple distinct P-5 operator numbers in one file",
    default_severity=Severity.HIGH,
)
def rrc002_operator_mismatch(rows: Iterable[Row], rrc: RRCColumns,
                             production_period: date | None = None) -> list[Issue]:
    col = rrc.operator
    out: list[Issue] = []
    if not col:
        return out
    seen: Counter[str] = Counter()
    first_line: dict[str, int] = {}
    for r in rows:
        v = (r.text(col) or "").strip()
        if not v:
            continue
        seen[v] += 1
        first_line.setdefault(v, r.line)
    if len(seen) <= 1:
        return out
    for op, n in seen.most_common():
        out.append(Issue(
            rule_id="RRC002_OPERATOR_MISMATCH",
            well_id=None,
            date=None,
            severity=Severity.HIGH,
            message=f"operator number {op!r} appears on {n} row(s); file must "
                    "carry one P-5 operator",
            source_row=first_line[op],
            column=col,
            observed=op,
            expected="exactly one P-5 operator number per file",
            original_value=op,
            context={"occurrences": n},
        ))
    return out


def _check_codes(
    rows: Iterable[Row],
    code_col: str,
    volume_col: str | None,
    tables: dict[int, str],
    legacy: dict[int, str] = {},
    production_period: date | None = None,
    kind: str = OIL,
) -> list[Issue]:
    """Shared disposition-code validation for one fluid column.

    Every finding carries the *owner* rule's ID — RRC003 for oil,
    RRC004 for gas — with a message distinguishing the failure mode. Rule IDs
    are permanent; the registered plumbing rule drives the ID so --rule
    filtering and audit logs line up.
    """
    owner = "RRC003_OIL_UNPARSEABLE_OR_UNKNOWN_CODE" if kind == OIL \
        else "RRC004_GAS_UNPARSEABLE_OR_UNKNOWN_CODE"
    out: list[Issue] = []
    for r in rows:
        raw = (r.text(code_col) or "").strip()
        if raw == "":
            continue
        try:
            code = int(raw)
        except ValueError:
            out.append(Issue(
                rule_id=owner,
                well_id=r.well_id,
                date=r.date,
                severity=Severity.HIGH,
                message=f"{kind} disposition code is not an integer",
                source_row=r.line,
                column=code_col,
                observed=raw,
                expected="an integer from the printed disposition code table",
                original_value=raw,
            ))
            continue
        if code in legacy and (
            production_period is None or production_period >= date(2021, 9, 1)
        ):
            out.append(Issue(
                rule_id=owner,
                well_id=r.well_id,
                date=r.date,
                severity=Severity.MEDIUM,
                message=f"{kind} disposition code {code} was retired for "
                        "September 2021 forward",
                source_row=r.line,
                column=code_col,
                observed=str(code),
                expected="a current disposition code (10 = Flared, 11 = Vented)",
                suggestion=legacy.get(code),
                original_value=raw,
            ))
            continue
        if code not in tables:
            out.append(Issue(
                rule_id=owner,
                well_id=r.well_id,
                date=r.date,
                severity=Severity.HIGH,
                message=f"{kind} disposition code {code} not in the current "
                        "printed Form PR table",
                source_row=r.line,
                column=code_col,
                observed=raw,
                expected="a code from the printed disposition code table",
                original_value=raw,
            ))
        if volume_col:
            vol = r.num(volume_col)
            if vol is None or vol == 0:
                out.append(Issue(
                    rule_id=owner,
                    well_id=r.well_id,
                    date=r.date,
                    severity=Severity.LOW,
                    message=f"{kind} disposition code {code} has no "
                            "disposition volume",
                    source_row=r.line,
                    column=volume_col,
                    observed="0" if vol is None else str(vol),
                    expected="a non-zero disposition volume when a code is used",
                    original_value=raw,
                    context={"code": code},
                ))
    return out


@rrc_rule(
    "RRC003_OIL_UNPARSEABLE_OR_UNKNOWN_CODE",
    description="Oil disposition code not in the printed Form PR Table 1",
    default_severity=Severity.HIGH,
)
def rrc003_oil_codes(rows: Iterable[Row], rrc: RRCColumns,
                     production_period: date | None = None) -> list[Issue]:
    if not rrc.oil_code:
        return []
    return _check_codes(
        rows, rrc.oil_code, rrc.oil_volume, OIL_DISPOSITION_CODES,
        production_period=production_period, kind=OIL,
    )


@rrc_rule(
    "RRC004_GAS_UNPARSEABLE_OR_UNKNOWN_CODE",
    description="Gas disposition code not in the printed Form PR Table 2",
    default_severity=Severity.HIGH,
)
def rrc004_gas_codes(rows: Iterable[Row], rrc: RRCColumns,
                     production_period: date | None = None) -> list[Issue]:
    if not rrc.gas_code:
        return []
    return _check_codes(
        rows, rrc.gas_code, rrc.gas_volume, GAS_DISPOSITION_CODES,
        legacy=GAS_LEGACY_NOTES, production_period=production_period, kind=GAS,
    )


@rrc_rule(
    "RRC007_VOLUME_WITHOUT_CODE",
    description="Disposition volume reported with no disposition code",
    default_severity=Severity.MEDIUM,
)
def rrc007_volume_without_code(rows: Iterable[Row], rrc: RRCColumns,
                               production_period: date | None = None) -> list[Issue]:
    out: list[Issue] = []
    pairs = ((rrc.oil_volume, rrc.oil_code, OIL), (rrc.gas_volume, rrc.gas_code, GAS))
    for vol_col, code_col, kind in pairs:
        if not vol_col:
            continue
        if not code_col:
            continue
        for r in rows:
            vol = r.num(vol_col)
            if vol is None or vol == 0:
                continue
            if (r.text(code_col) or "").strip() == "":
                out.append(Issue(
                    rule_id="RRC007_VOLUME_WITHOUT_CODE",
                    well_id=r.well_id,
                    date=r.date,
                    severity=Severity.MEDIUM,
                    message=f"{kind} disposition volume {vol} has no "
                            "disposition code",
                    source_row=r.line,
                    column=vol_col,
                    observed=str(vol),
                    expected="a disposition code on the same row",
                    original_value=r.text(vol_col) or "",
                ))
    return out


@rrc_rule(
    "RRC008_FLARE_REMARK_MISSING",
    description="Flared/Vented gas code without the AR/AE/EP/EX remark",
    default_severity=Severity.MEDIUM,
)
def rrc008_flare_remark_missing(rows: Iterable[Row], rrc: RRCColumns,
                                production_period: date | None = None) -> list[Issue]:
    code_col, remarks_col = rrc.gas_code, rrc.remarks
    out: list[Issue] = []
    if not code_col or not remarks_col:
        return out
    flare = (10, 11)
    for r in rows:
        raw = (r.text(code_col) or "").strip()
        if raw == "":
            continue
        try:
            code = int(raw)
        except ValueError:
            continue
        if code not in flare:
            continue
        remark = (r.text(remarks_col) or "").strip().upper()
        if not any(tok in remark for tok in FLARE_REMARK_TOKENS):
            out.append(Issue(
                rule_id="RRC008_FLARE_REMARK_MISSING",
                well_id=r.well_id,
                date=r.date,
                severity=Severity.MEDIUM,
                message=f"gas disposition code {code} (Flared/Vented) requires "
                        "an AR/AE/EP/EX remark",
                source_row=r.line,
                column=remarks_col,
                observed=remark,
                expected="one of AR, AE, EP, EX in REMARKS",
                suggestion="add the authorization letter: AR = Authorized by "
                            "Rule, AE = Authorized by Exception, "
                            "EP = Exception Pending, EX = Exempt",
                original_value=r.text(remarks_col) or "",
            ))
    return out


@rrc_rule(
    "RRC009_DISTRICT_MISSING",
    description="PR row carries no RRC district number",
    default_severity=Severity.MEDIUM,
)
def rrc009_district_missing(rows: Iterable[Row], rrc: RRCColumns,
                            production_period: date | None = None) -> list[Issue]:
    col = rrc.district
    out: list[Issue] = []
    if not col:
        return out
    for r in rows:
        if (r.text(col) or "").strip() == "":
            out.append(Issue(
                rule_id="RRC009_DISTRICT_MISSING",
                well_id=r.well_id,
                date=r.date,
                severity=Severity.MEDIUM,
                message="row carries no RRC district number",
                source_row=r.line,
                column=col,
                observed="",
                expected="a district number 1-9",
                original_value="",
            ))
    return out


@rrc_rule(
    "RRC010_DISTRICT_OUT_OF_RANGE",
    description="RRC district number outside 1-9",
    default_severity=Severity.HIGH,
)
def rrc010_district_out_of_range(rows: Iterable[Row], rrc: RRCColumns,
                                 production_period: date | None = None) -> list[Issue]:
    col = rrc.district
    out: list[Issue] = []
    if not col:
        return out
    for r in rows:
        v = (r.text(col) or "").strip()
        if not v:
            continue
        if not (v.isdigit() and 1 <= int(v) <= 9):
            out.append(Issue(
                rule_id="RRC010_DISTRICT_OUT_OF_RANGE",
                well_id=r.well_id,
                date=r.date,
                severity=Severity.HIGH,
                message=f"district {v!r} is not a valid RRC district (1-9)",
                source_row=r.line,
                column=col,
                observed=v,
                expected="a district number 1-9",
                original_value=v,
            ))
    return out


def summarize_operator(rows: Iterable[Row], rrc: RRCColumns) -> dict:
    """Operator numbers present, for the report header."""
    if not rrc.operator:
        return {"columns": [], "operators": []}
    ops = sorted({
        (r.text(rrc.operator) or "").strip()
        for r in rows if (r.text(rrc.operator) or "").strip()
    })
    return {"columns": [rrc.operator], "operators": ops}


def run_rrc_rules(
    rows: list[Row],
    rrc: RRCColumns,
    *,
    rule_ids: list[str] | None = None,
    production_period: date | None = None,
) -> list[Issue]:
    """Execute the RRC filing layer."""
    selected = rule_ids or list(RRC_RULES.keys())
    issues: list[Issue] = []
    for rid in selected:
        fn = RRC_RULES.get(rid)
        if fn is None:
            raise KeyError(f"unknown RRC rule: {rid}")
        issues.extend(fn(rows, rrc, production_period))
    return issues


def run_all(
    rows: list[Row],
    columns: list[str],
    rrc: RRCColumns,
    *,
    ceilings: dict[str, float] | None = None,
    unit_declarations: dict[str, str] | None = None,
    production_period: date | None = None,
    rule_ids: list[str] | None = None,
) -> list[Issue]:
    """Foundation layer, then the RRC filing layer.

    ``rule_ids`` filters the RRC filing layer only, matching the CLI's --rule
    surface. The foundation (haql-qc) layer always runs: a filing with an
    unparseable number is not ready to validate against a form, no matter how
    the user selected RRC rules.
    """
    issues = qc_run_all(
        rows, columns, ceilings=ceilings, unit_declarations=unit_declarations,
    )
    issues.extend(run_rrc_rules(
        rows, rrc, rule_ids=rule_ids, production_period=production_period,
    ))
    return issues