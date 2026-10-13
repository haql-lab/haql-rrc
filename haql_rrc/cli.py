"""CLI: haql-rrc — RRC filing check with a deadline clock.

Two UX personas, one command:

Accountant mode — ``haql-rrc production.csv``. Positional path, auto-detected
columns, a printed deadline clock, and an HTML exception sheet that opens by
default.

Engineer mode — ``haql-rrc -i export.csv --non-interactive --fail-on medium``.
Explicit flags, batch-friendly outputs, no prompts.

Shared command surface (single command, no git-style subcommands except
``demo``): run, ``demo``, ``--list-rules``, ``--version``, ``--license-status``.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import webbrowser
from datetime import date, datetime, timezone
from pathlib import Path

from haql_qc._version import RULESET_VERSION as QC_RULESET_VERSION
from haql_qc.loader import LoadError as QCLoadError
from haql_qc.loader import load_production_csv
from haql_qc.schema import AuditReport

from . import __version__
from ._version import RULESET_VERSION
from .columnmap import map_rrc_columns, mapped_fields
from .demo import write_demo
from .domain import FORM_REGISTRY, deadline_for
from .fines import estimate_exposure, format_exposure
from .htmlreport import render_html
from .resolve import render_amendment, resolve_interactive
from .rules import (
    RRC_RULE_META,
    RRC_RULES,
    RRCColumns,
    run_all,
)

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_NO_LICENSE = 3

_FIELDS = [f for f in RRCColumns.__dataclass_fields__]


def _fail(msg: str, code: int = EXIT_USAGE) -> int:
    print(f"haql-rrc: {msg}", file=sys.stderr)
    return code


def _check_license(licensing, explicit=None, *, force_noninteractive: bool = False
                   ) -> tuple[bool, str]:
    """Check the license, prompting for first-time activation on a terminal.

    Mirrors haql-qc's activation flow: a user who just installed the package
    and ran the tool for the first time on a real terminal gets a one-off
    "paste your license key" prompt. A valid pasted key is saved to
    ``~/.config/haql/license.key`` so the next run finds it silently. Pressing
    Enter continues in free evaluation mode -- nothing here blocks an
    unlicensed run unless ``--require-license`` turns the gate on.

    Never prompts when stdin is not a terminal (CI, cron, pipes), nor when
    ``--non-interactive`` was passed.
    """
    result = licensing.check(explicit)
    if result.valid or force_noninteractive or not sys.stdin.isatty():
        return result.valid, result.reason

    print(
        f"haql-rrc: no valid license found ({result.reason}).\n"
        "Paste your license key (HAQL1.<payload>.<signature>), or press "
        "Enter to continue in free evaluation mode: ",
        end="",
        flush=True,
    )
    try:
        pasted = input()
    except (EOFError, KeyboardInterrupt):
        pasted = ""
    token = (pasted or "").strip()
    if not token:
        print("(free evaluation mode)", flush=True)
        return False, "no license entered; continuing in evaluation mode"

    verified = licensing.verify_token(token)
    if not verified.valid:
        print(f"haql-rrc: entered license rejected: {verified.reason}", flush=True)
        return False, f"entered license rejected: {verified.reason}"

    saved = licensing.save_license_token(token)
    if saved is not None:
        print(f"License saved to {saved}.", flush=True)
    return True, "license activated for this run"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_map_flags(raw: list[str] | None, rrc: RRCColumns,
                     columns: list[str]) -> tuple[RRCColumns, dict[str, str]]:
    if not raw:
        return rrc, {}
    allowed = set(_FIELDS)
    overrides: dict[str, str] = {}
    for item in raw:
        if "=" not in item:
            raise ValueError(f"malformed --map {item!r}; expected ROLE=COLUMN")
        role, column = item.split("=", 1)
        role = role.strip()
        column = column.strip()
        if role not in allowed:
            raise ValueError(f"unknown --map role {role!r}; roles: {sorted(allowed)}")
        if role == "operator":
            pass
        if column not in columns:
            raise ValueError(
                f"--map {role}={column!r}: column {column!r} not in file "
                f"({columns})"
            )
        overrides[role] = column
    merged = {f: getattr(rrc, f) for f in _FIELDS}
    merged.update(overrides)
    return RRCColumns(**merged), overrides


def _declare_text_columns(rows, rrc: RRCColumns,
                          extra: list[str] | None = None) -> None:
    """Mark known-text roles so the QC layer never profiles them numeric.

    The loader decides column type from the data; a sparse text column (a
    single EX in REMARKS) falls below its sample threshold and is assumed
    numeric, which then reports QC003 for perfectly legal remark tokens.
    Filing columns whose domain is text — remarks and the corrected flag —
    never profile as numeric, and the user can add more via --text-column.
    """
    known_text = {c for c in (rrc.remarks, rrc.corrected) if c}
    if extra:
        known_text.update(x.strip() for x in extra if x.strip())
    if not known_text:
        return
    for r in rows:
        r.invalid_numeric.difference_update(known_text)


def _deadline_line(production_month: date | None, today: date) -> str:
    if production_month is None:
        return "  deadline: no production-month marker found; pass --month YYYY-MM"
    try:
        d = deadline_for(FORM_REGISTRY["PR"], production_month)
    except Exception:  # noqa: BLE001
        return "  deadline: couldn't compute"
    days = d.days_remaining(today)
    when = f"due {d.due.isoformat()}"
    if days > 0:
        when += f" · {days} day(s) to file"
    elif days == 0:
        when += " · due TODAY (by 12:00 noon CST)"
    else:
        when += f" · {-days} day(s) OVERDUE"
    return f"  {d.form_id} {when}"


def _production_month_from_rows(rows) -> date | None:
    """Derive the production month from row dates, best-effort."""
    months: set[tuple[int, int]] = set()
    for r in rows:
        if r.date:
            months.add((int(r.date[:4]), int(r.date[5:7])))
    if not months:
        return None
    y, m = max(months)
    return date(y, m, 1)


def _build_report(rows, columns, input_path: Path, *, rrc: RRCColumns,
                  ceilings, unit_declarations, production_month,
                  overrides, rule_ids=None) -> AuditReport:
    audit = AuditReport(
        tool="haql-rrc",
        tool_version=__version__,
        input_path=str(input_path.resolve()),
        input_sha256=_sha256(input_path),
        run_started=_now(),
        ruleset_version=RULESET_VERSION,
    )
    audit.rows_read = len(rows)
    audit.wells_seen = len({r.well_id for r in rows if r.well_id})
    audit.config["qc_ruleset_version"] = QC_RULESET_VERSION
    audit.config["columns"] = columns
    audit.config["rrc_column_map"] = mapped_fields(rrc)
    audit.config["rrc_override"] = overrides
    if unit_declarations:
        audit.config["unit_declarations"] = unit_declarations
    if ceilings:
        audit.config["ceilings"] = ceilings
    if production_month:
        audit.config["production_month"] = production_month.isoformat()

    try:
        from haql_qc import licensing as qc_lic

        lic = qc_lic.check(None)
        if lic.license is not None:
            audit.config["license"] = {
                "company": lic.license.company,
                "tier": lic.license.tier,
                "seats": lic.license.seats,
                "expires": lic.license.expires,
                "valid": lic.valid,
            }
    except Exception:  # noqa: BLE001 - licensing must never break a filing run
        pass

    issues = run_all(
        rows, columns, rrc,
        ceilings=ceilings,
        unit_declarations=unit_declarations,
        production_period=production_month,
        rule_ids=rule_ids,
    )
    audit.extend(issues)
    audit.run_finished = _now()
    return audit


def _print_issues(issues) -> None:
    by_rule: dict[str, int] = {}
    for i in issues:
        by_rule[i.rule_id] = by_rule.get(i.rule_id, 0) + 1
    if not by_rule:
        return
    print("  by rule:")
    for rid, n in sorted(by_rule.items()):
        print(f"    {rid:<42} {n}")


def _cmd_run(args, today: date) -> int:
    input_path = Path(args.input)
    if not input_path.exists():
        return _fail(f"input not found: {input_path}")

    try:
        rows, columns, _report = load_production_csv(
            input_path,
            well_column=args.well_column,
            date_column=args.date_column,
        )
    except QCLoadError as e:
        return _fail(f"failed to read input: {e}")
    except Exception as e:  # noqa: BLE001
        return _fail(f"failed to read input: {e}")

    rrc = map_rrc_columns(columns)
    try:
        rrc, overrides = _parse_map_flags(args.map_columns, rrc, columns)
    except ValueError as e:
        return _fail(str(e))

    _declare_text_columns(rows, rrc, extra=args.text_column)

    if args.list_map:
        for role in _FIELDS:
            col = getattr(rrc, role)
            print(f"  {role:<12} -> {col or 'unmapped'}")
        return 0

    production_month = None
    if args.month:
        month_raw = args.month.strip()
        if len(month_raw) == 7 and month_raw[4] == "-":
            month_raw += "-01"
        try:
            production_month = date.fromisoformat(month_raw)
            if production_month.day != 1:
                production_month = production_month.replace(day=1)
        except ValueError:
            return _fail(f"bad --month {args.month!r}; expected YYYY-MM or YYYY-MM-DD")
    else:
        production_month = _production_month_from_rows(rows)

    if args.deadline:
        print(_deadline_line(production_month, today))

    ceilings = None
    if args.ceiling_oil or args.ceiling_water or args.ceiling_gas:
        ceilings = {
            "oil": float(args.ceiling_oil or 0),
            "water": float(args.ceiling_water or 0),
            "gas": float(args.ceiling_gas or 0),
        }

    units = None
    if args.declare_unit:
        units = {}
        for item in args.declare_unit:
            if "=" not in item:
                return _fail(f"malformed --declare-unit {item!r}; expected COLUMN=UNIT")
            col, unit = item.split("=", 1)
            units[col.strip()] = unit.strip()

    if args.rules:
        unknown = [r for r in args.rules if r not in RRC_RULES]
        if unknown:
            return _fail(f"unknown rule(s): {unknown}; RRC rules: "
                         f"{sorted(RRC_RULES)}")

    audit = _build_report(
        rows, columns, input_path,
        rrc=rrc,
        ceilings=ceilings,
        unit_declarations=units,
        production_month=production_month,
        overrides=overrides,
        rule_ids=args.rules,
    )

    if args.resolve:
        decisions = resolve_interactive(audit.issues)
        render_amendment(audit, decisions, output_path=args.amendment)

    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = audit.to_jsonl() if args.format == "jsonl" else audit.to_json()
    out.write_text(payload, encoding="utf-8")

    html_path: Path | None = None
    if not args.no_html:
        html_path = out.with_suffix(".html")
        deadline = None
        if production_month:
            try:
                deadline = deadline_for(FORM_REGISTRY["PR"], production_month)
            except Exception:  # noqa: BLE001
                deadline = None
        html_path.write_text(
            render_html(
                audit,
                rrc_columns=mapped_fields(rrc),
                deadline=deadline,
                fines=estimate_exposure(audit.issues, fine_rate=args.fine_rate),
            ),
            encoding="utf-8",
        )

    s = audit.summary()
    sev = s["by_severity"]
    print(f"rows={s['rows_read']} leases={s['wells_seen']} issues={s['issue_count']}")
    print(
        "  critical={critical} high={high} medium={medium} low={low} "
        "info={info}".format(**sev)
    )
    _print_issues(audit.issues)
    print(f"  fingerprint sha256={audit.input_sha256[:16]}…")
    exposure = format_exposure(
        estimate_exposure(audit.issues, fine_rate=args.fine_rate)
    )
    print(f"  {exposure}")
    if html_path:
        print(f"  exception sheet -> {html_path}")
    print(f"  report -> {out}")

    if html_path and args.open:
        try:
            webbrowser.open(html_path.resolve().as_uri())
        except Exception:  # noqa: BLE001
            pass

    if args.fail_on != "never":
        order = ["critical", "high", "medium", "low", "info"]
        for lvl in order[: order.index(args.fail_on) + 1]:
            if sev.get(lvl, 0) > 0:
                return EXIT_FINDINGS
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="haql-rrc",
        description="RRC Form PR filing check with a deadline clock.",
    )
    p.add_argument("path", nargs="?", help="PR export to check (accountant mode)")
    p.add_argument("-i", "--input",
                   help="PR export to check when no positional path is used "
                        "(engineer mode)")
    p.add_argument("-m", "--month",
                   help="production month as YYYY-MM (deadline clock; default "
                        "inferred from the row dates)")
    p.add_argument("--report", "-r", default="rrc-audit.json",
                   help="audit JSON output path")
    p.add_argument("--format", choices=["json", "jsonl"], default="json")
    p.add_argument("--no-html", action="store_true",
                   help="skip writing the HTML exception sheet")
    p.add_argument("--open", action="store_true", default=True,
                   help="open the exception sheet in the browser (default)")
    p.add_argument("--no-open", dest="open", action="store_false",
                   help="do not open the browser")
    p.add_argument("--resolve", action="store_true",
                   help="walk findings as yes/no questions, then write an "
                        "amendment recipe")
    p.add_argument("--amendment", default="amendment.txt",
                   help="amendment recipe output (used with --resolve)")
    p.add_argument("--map", "-M", dest="map_columns", action="append",
                   metavar="ROLE=COLUMN",
                   help="override an auto-detected column, e.g. --map "
                        "operator=OP_NO (repeatable)")
    p.add_argument("--list-map", action="store_true",
                   help="print the column mapping and exit")
    p.add_argument("--well-column", default="LEASE_NO",
                   help="well/lease identifier column (default LEASE_NO)")
    p.add_argument("--date-column", default="PROD_DATE",
                   help="date column (default PROD_DATE)")
    p.add_argument("--ceiling-oil", default=0)
    p.add_argument("--ceiling-water", default=0)
    p.add_argument("--ceiling-gas", default=0)
    p.add_argument("--declare-unit", action="append", metavar="COLUMN=UNIT")
    p.add_argument("--text-column", action="append", metavar="COLUMN",
                   help="declare a column as text so it never profiles "
                        "numeric (repeatable)")
    p.add_argument("--rule", "-R", action="append", dest="rules",
                   help="run only this RRC rule (repeatable)")
    p.add_argument("--fail-on", choices=["critical", "high", "medium", "low",
                                         "info", "never"], default="never")
    p.add_argument("--fine-rate", type=float, default=0.0, metavar="USD",
                   help="operator-supplied exposure per filing finding; "
                        "0 (default) asserts no dollar amount")
    p.add_argument("--deadline", action="store_true", default=True,
                   help="print the PR deadline clock (default)")
    p.add_argument("--no-deadline", dest="deadline", action="store_false",
                   help="suppress the deadline clock")
    p.add_argument("--non-interactive", action="store_true",
                   help="no prompts; implies --no-open")
    p.add_argument("--list-rules", action="store_true",
                   help="print the RRC filing ruleset and exit")
    p.add_argument(
        "--license-file",
        help=(
            "path to a signed HAQL1 license. Defaults to $HAQL_LICENSE_FILE, "
            "then $HAQL_LICENSE, then ~/.config/haql/license.key."
        ),
    )
    p.add_argument(
        "--require-license",
        action="store_true",
        help=(
            "refuse to run without a valid, unexpired, correctly signed license. "
            "Exit code 3. Off by default, so the free evaluation tier keeps "
            "working; distribution builds are expected to turn it on."
        ),
    )
    p.add_argument(
        "--license-status",
        action="store_true",
        help="print license status as JSON and exit (exit code 3 if not valid)",
    )
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__} (ruleset {RULESET_VERSION})")
    argv = list(sys.argv[1:] if argv is None else argv)
    args = p.parse_args(argv)

    if args.license_status:
        import json as _json

        from haql_qc import licensing

        result = licensing.check(args.license_file)
        print(_json.dumps(result.summary(), indent=2, sort_keys=True))
        return 0 if result.valid else EXIT_NO_LICENSE

    if args.list_rules:
        print(f"haql-rrc {__version__} · RRC filing ruleset {RULESET_VERSION}")
        print("embedding-point qc rules (from haql-qc) inherit ruleset "
              f"{QC_RULESET_VERSION}\n")
        for rid in sorted(RRC_RULES):
            m = RRC_RULE_META[rid]
            print(f"{rid:<42} [{m['default_severity']:<8}] {m['description']}")
        return 0

    if args.non_interactive:
        args.open = False

    # The gate runs before any input is read, so an unlicensed caller does no
    # work and cannot obtain findings from a build that requires payment.
    if args.require_license:
        from haql_qc import licensing

        valid, _reason = _check_license(
            licensing, args.license_file, force_noninteractive=args.non_interactive
        )
        if not valid:
            r = licensing.check(args.license_file)
            return _fail(
                f"license required and not satisfied: {r.reason}. "
                f"Set $HAQL_LICENSE, or pass --license-file. "
                f"Searched: {[str(p) for p in licensing.DEFAULT_LICENSE_PATHS]}.",
                code=EXIT_NO_LICENSE,
            )

    if not args.input and not args.path:
        p.print_usage()
        return _fail("one of a path or --input is required "
                     "(or run 'haql-rrc demo')")
    if args.input and args.path:
        return _fail("give --input OR a positional path, not both")

    effective_input = args.input or args.path
    if effective_input in ("demo", "--demo"):
        out = write_demo("demo_pr.csv")
        print(f"wrote synthetic specimen -> {out}")
        print("then: haql-rrc demo_pr.csv")
        return 0

    # First-run activation on the default (evaluation) path: an interactive
    # user who just installed the package gets the one-off "paste your key"
    # prompt before the filing check runs.
    from haql_qc import licensing as _activation

    _valid, _reason = _check_license(
        _activation, args.license_file, force_noninteractive=args.non_interactive
    )
    del _reason

    args.input = effective_input
    assert args.input
    return _cmd_run(args, date.today())


if __name__ == "__main__":
    raise SystemExit(main())