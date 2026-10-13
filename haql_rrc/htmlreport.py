"""One-page HTML exception sheet.

The HTML report is the client-facing product: a single self-contained page a
small operator can hand to a production accountant, styled to match the haql
site's hero panel, with the same severity colour language the CLI uses. It is
generated from the same ``Issue`` list that goes into the JSON audit report, so
the two can never disagree about what was found.

No remote assets, no fonts fetched from the network: the page must open offline
(the tool's own selling point) and be printable to PDF for the file.
"""

from __future__ import annotations

from html import escape
from typing import Any

from haql_qc.schema import AuditReport, Severity

from ._version import RULESET_VERSION

_SEVERITY_ORDER = (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM,
                   Severity.LOW, Severity.INFO)

_SEVERITY_COLOR = {
    "critical": "#b91c1c",
    "high": "#c2410c",
    "medium": "#b45309",
    "low": "#1e40af",
    "info": "#475569",
}

_SEVERITY_BG = {
    "critical": "#fef2f2",
    "high": "#fff7ed",
    "medium": "#fffbeb",
    "low": "#eff6ff",
    "info": "#f8fafc",
}

_SITE_INDIGO = "#4338ca"


def _esc(value: Any) -> str:
    return escape("" if value is None else str(value))


def _severity_badge(sev: str) -> str:
    color = _SEVERITY_COLOR.get(sev, "#475569")
    bg = _SEVERITY_BG.get(sev, "#f8fafc")
    return (
        f'<span class="sev" style="color:{color};background:{bg};'
        f'border:1px solid {color};border-radius:9999px;'
        f'padding:1px 9px;font-size:0.72rem;font-weight:600;'
        f'letter-spacing:0.03em;text-transform:uppercase;">{sev}</span>'
    )


def render_html(report: AuditReport, *, rrc_columns=None, deadline=None,
                fines=None) -> str:
    """Build the standalone HTML page for a completed run."""
    s = report.summary()
    sev = s["by_severity"]
    total = s["issue_count"]

    # ---- header block, styled like the marketing site hero
    fair = total == 0
    hero_bg = "#0f172a" if fair else "#111827"
    hero_accent = "#22d3ee" if fair else _SITE_INDIGO
    hero_line = ("Ready to file — no findings." if fair
                 else f"{total} finding{'s' if total != 1 else ''} before filing.")

    deadlines_html = ""
    if deadline is not None:
        d = deadline
        status = "text" if d.days_remaining() >= 0 else "danger"
        label = ("days to file" if d.days_remaining() >= 0 else "days overdue")
        deadlines_html = (
            f'<div class="deadline"><span class="dl-label">{_esc(d.form_id)} '
            f'due {_esc(d.due.isoformat())}</span> '
            f'<span class="dl-days" style="font-weight:700;font-size:1.35rem;color:'
            f'{"#b00020" if status == "danger" else "inherit"}">'
            f'{max(d.days_remaining(), 0)}</span> '
            f'<span class="dl-label">{label}</span></div>'
        )

    fines_html = ""
    if fines is not None and fines:
        quantified = [e for e in fines if e.quantified]
        if quantified:
            total_fine = sum(e.amount for e in quantified)
            rows = "".join(
                f'<tr><td class="rule-id">{_esc(e.rule_id)}</td>'
                f'<td class="num">{e.count}</td>'
                f'<td class="num">{_esc(f"${e.amount:,.2f}")}</td></tr>'
                for e in quantified
            )
            fines_html = (
                f'<section class="block fines"><h2>Fine exposure</h2>'
                f'<p class="config">operator-supplied rate '
                f'${quantified[0].rate_per_finding:,.2f}/finding — not asserted '
                f'by the tool.</p>'
                f'<table><thead><tr><th>Rule</th><th>Rows</th>'
                f'<th>Exposure</th></tr></thead><tbody>{rows}</tbody></table>'
                f'<p style="font-weight:700;margin:0.5rem 0 0;">'
                f'Total ~${total_fine:,.2f}</p></section>'
            )

    # ---- group issues by severity, then by rule
    by_rule: dict[str, dict] = {}
    for issue in report.issues:
        bucket = by_rule.setdefault(issue.rule_id, {
            "severity": issue.severity.value, "message": issue.message,
            "count": 0, "well_ids": set(),
        })
        bucket["count"] += 1
        if issue.well_id:
            bucket["well_ids"].add(issue.well_id)

    sections = []
    for sev_value in ("critical", "high", "medium", "low", "info"):
        hits = [
            (rid, b) for rid, b in sorted(by_rule.items())
            if b["severity"] == sev_value
        ]
        if not hits:
            continue
        rows = "".join(
            f'<tr><td class="rule-id">{_esc(rid)}</td>'
            f'<td>{_esc(b["message"])}</td>'
            f'<td class="num">{b["count"]}</td>'
            f'<td class="num">{len(b["well_ids"])}</td></tr>'
            for rid, b in hits
        )
        sections.append(
            f'<section class="block" '
            f'style="border-top:3px solid {_SEVERITY_COLOR.get(sev_value)};">'
            f'<h2 style="color:{_SEVERITY_COLOR.get(sev_value)};">'
            f'{sev_value.title()}</h2>'
            f'<table><thead><tr><th>Rule</th><th>Finding</th>'
            f'<th>Rows</th><th>Wells</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></section>'
        )
    findings = "".join(sections) if sections else (
        '<p class="clean-note" style="color:#16a34a;font-weight:600;">'
        'No exceptions to report.</p>'
    )

    example_issue = next((i for i in report.issues if i.source_row), None)
    detail = ""
    if example_issue:
        msg = _esc(example_issue.message)
        row = example_issue.source_row
        if example_issue.observed is not None:
            msg += f" — observed <code>{_esc(example_issue.observed)}</code>"
        if example_issue.expected:
            msg += f", expected <code>{_esc(example_issue.expected)}</code>"
        if example_issue.suggestion:
            msg += f". <em>{_esc(example_issue.suggestion)}</em>"
        detail = (
            f'<section class="block first-hit"><h2>First hit, row {row}</h2>'
            f'<p>{msg}</p></section>'
        )

    mapping_html = ""
    if rrc_columns:
        rows = "".join(
            f"<tr><td>{_esc(role)}</td><td>"
            f"{_esc(col) if col is not None else '<em>unmapped</em>'}</td></tr>"
            for role, col in rrc_columns.items()
        )
        mapping_html = (
            f'<section class="block mapping"><h2>Column mapping</h2>'
            f'<table class="mapping-table"><tbody>{rows}</tbody></table></section>'
        )

    fingerprint = report.input_sha256
    tool_line = (
        f"{report.tool} {report.tool_version} · ruleset {report.ruleset_version}"
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Form PR exception sheet — {_esc(report.input_path)}</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font:15px/1.55 -apple-system, "Segoe UI", Roboto,
        "Helvetica Neue", sans-serif; background:#f8fafc; color:#0f172a; }}
  .hero {{ color:#f8fafc; padding:2.2rem 2.5rem; }}
  .hero .kicker {{ text-transform:uppercase; letter-spacing:0.14em;
        font-size:0.75rem; opacity:0.75; }}
  .hero h1 {{ margin:0.35rem 0 0.6rem; font-size:1.9rem; line-height:1.15;
        border-left:4px solid; padding-left:0.85rem; }}
  .hero .fine {{ color:#cbd5e1; margin:0.2rem 0 0.8rem; }}
  .stat-row {{ display:flex; gap:1.5rem; flex-wrap:wrap; margin-top:1rem; }}
  .stat {{ background:rgba(255,255,255,0.07); border:1px solid
        rgba(255,255,255,0.15); border-radius:12px; padding:0.75rem 1.1rem; }}
  .stat .n {{ font-size:1.6rem; font-weight:800; }}
  .stat .k {{ font-size:0.72rem; text-transform:uppercase;
        letter-spacing:0.08em; color:#cbd5e1; }}
  .wrap {{ max-width:880px; margin:0 auto; padding:0 1.25rem 3rem; }}
  .block {{ background:#ffffff; border:1px solid #e2e8f0; border-radius:12px;
        padding:1.1rem 1.4rem; margin-top:1.25rem; box-shadow:0 1px 2px
        rgba(15,23,42,0.04); }}
  .block h2 {{ margin:0 0 0.6rem; font-size:1.05rem; }}
  table {{ width:100%; border-collapse:collapse; }}
  th {{ text-align:left; font-size:0.72rem; text-transform:uppercase;
        letter-spacing:0.07em; color:#64748b; padding:0.25rem 0.5rem;
        border-bottom:1px solid #e2e8f0; }}
  td {{ padding:0.3rem 0.5rem; border-bottom:1px solid #f1f5f9; }}
  td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  td.rule-id {{ font-family:"SFMono-Regular", Menlo, Consolas, monospace;
        font-size:0.82rem; color:{_SITE_INDIGO}; }}
  code {{ background:#f1f5f9; border-radius:4px; padding:0 4px;
        font-family:"SFMono-Regular", Menlo, Consolas, monospace; }}
  .sev-column {{ white-space:nowrap; }}
  .deadline {{ display:flex; align-items:baseline; gap:0.6rem; }}
  .config {{ color:#64748b; font-size:0.82rem; }}
  .foot {{ margin-top:2rem; color:#94a3b8; font-size:0.78rem;
        border-top:1px solid #e2e8f0; padding-top:0.9rem; }}
  @media print {{ .hero {{ background:#0f172a !important; }} }}
</style>
</head>
<body>
<div class="hero" style="background:{hero_bg};">
  <div class="kicker">haql-rrc · RRC filing check</div>
  <h1 style="border-color:{hero_accent};">{hero_line}</h1>
  <p class="fine">{_esc(report.input_path)} · fingerprint {fingerprint}</p>
  <div class="stat-row">
    <div class="stat"><div class="n">{s["rows_read"]}</div>
      <div class="k">rows read</div></div>
    <div class="stat"><div class="n">{s["wells_seen"]}</div>
      <div class="k">wells / leases</div></div>
    <div class="stat"><div class="n" style="color:{hero_accent};">{total}</div>
      <div class="k">findings</div></div>
    <div class="stat"><div class="n">{sev["critical"] + sev["high"]}</div>
      <div class="k">high+</div></div>
    {deadlines_html}
  </div>
</div>
<div class="wrap">
  {detail}
  {findings}
  {fines_html}
  {mapping_html}
  <p class="config">Columns: {_esc(", ".join(sorted(report.config or {})))}</p>
  <div class="foot">{tool_line} · ruleset {_esc(RULESET_VERSION)} · generated
    {_esc(report.run_started)} · haql</div>
</div>
</body>
</html>
"""