"""Guided resolve mode: turn findings into an amendment, one question at a time.

The point of the number is the calendar the accountant is on. A finding means
a decision, and a decision the tool prompts for beats a finding the accountant
skims past. Resolve walks the actionable findings and lets a person either
confirm the value as-is (the RRC genuinely wants it that way) or accept the
tool's suggestion, then emits a short amendment report listing exactly what is
about to be re-filed and why.

Read-only, always. The amendment report is a text recipe — NOT a mutation of
the original file. Whether to open it is the accountant's call.
"""

from __future__ import annotations

from typing import Any

from haql_qc.schema import Correction, Issue, Severity


def _prompt_yes_no(question: str) -> bool:
    """One blocking yes/no. Defaults to no when the console is not a TTY."""

    try:
        answer = input(question + " (y/N) ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def _severity_word(sev: Severity) -> str:
    return {
        Severity.CRITICAL: "must fix",
        Severity.HIGH: "should fix",
        Severity.MEDIUM: "review",
        Severity.LOW: "check",
        Severity.INFO: "note",
    }.get(sev, "review")


def resolve_interactive(issues: list[Issue]) -> list[dict[str, Any]]:
    """Walk actionable issues, prompting on each.

    Returns the amendment entries: a list of
    ``{"issue": rule_id, "row": line, "decision": "keep"|"amended",
       "reason": text}``.
    """
    decisions: list[dict[str, Any]] = []
    # Only issues with a concrete observable are worth a question. Purely
    # descriptive INFO rows (e.g. an un-verifiable fingerprint) would just
    # annoy the accountant.
    actionable = [
        i for i in issues
        if i.observed is not None and str(i.observed) != ""
        and i.correction is not Correction.APPLIED
    ]
    for issue in actionable:
        label = (f"[{_severity_word(issue.severity)}] {issue.rule_id} "
             f"row {issue.source_row}")
        what = issue.message
        if issue.expected:
            what += f" (expected: {issue.expected})"
        print(f"{label}: {what}")
        print(f"    observed: {issue.observed or '(blank)'}")
        if issue.suggestion:
            print(f"    tool suggestion: {issue.suggestion}")

        keep = _prompt_yes_no("Keep this value as filed?")
        if keep:
            decisions.append({
                "issue": issue.rule_id,
                "row": issue.source_row,
                "decision": "keep",
                "reason": "operator confirmed the value",
            })
        else:
            amended = _prompt_yes_no("Use the suggested correction instead?")
            decisions.append({
                "issue": issue.rule_id,
                "row": issue.source_row,
                "decision": "amended" if amended else "keep",
                "reason": ("accepted tool suggestion"
                           if amended else "left as-is pending operator review"),
            })
    return decisions


def render_amendment(report, decisions: list[dict[str, Any]],
                     *, output_path: str) -> None:
    """Write the ready-to-file amendment recipe to ``output_path``.

    The amendment is the paperwork the accountant takes to RRC Online: which
    rows carry a corrected value, what changes, and the fingerprint of the
    file this was decided against. Rows are identity-anchored by ``source_row``
    (line in the original file) so the accountant can find them without
    trusting a re-derived key.
    """
    amended = [d for d in decisions if d["decision"] == "amended"]
    kept = [d for d in decisions if d["decision"] == "keep"]

    lines = [
        "haql-rrc amendment recipe",
        f"input: {report.input_path}",
        f"input sha256: {report.input_sha256}",
        f"ruleset: {report.ruleset_version}",
        "",
        "The rows below are the ones to re-file as corrections on Form PR",
        "using the \"Corrected Report\" flag. Values already correct require",
        "no action and are omitted.",
        "",
    ]
    if amended:
        lines.append(f"{len(amended)} row(s) to amend:")
        lines.append("-" * 60)
        for d in amended:
            lines.append(
                f"  row {d['row']:>7}  {d['issue']}  ->  {d['reason']}"
            )
    else:
        lines.append("No rows need amending; the file is ready to file as-is.")
    if kept:
        lines.append("")
        lines.append(
            f"{len(kept)} row(s) reviewed and kept (no amendment needed)."
        )

    payload = "\n".join(lines) + "\n"
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(payload)
    print(f"amendment recipe -> {output_path}")