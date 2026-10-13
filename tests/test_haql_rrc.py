"""Tests for the haql-rrc RRC filing layer.

stdlib ``unittest`` only — matches the haql-closeout precedent and runs on the
embedded (pip-less) interpreter. Test files are built with :class:`Row`
fixtures so the mapping layer and rule engine are exercised together.

Test inventory:
  * calendar (deadline math, month rollover)
  * columnmap (role detection, blocks, plain "Disposition Code")
  * rules (each RRC rule: fires when it must, silent when it must not,
    owner rule ID quoted on combination checks)
  * fines (exposure weighting, operator-supplied rate)
  * htmlreport (self-contained page renders the run)
  * cli (end-to-end demo run, --rule filter, --text-column suppression)
"""

from __future__ import annotations

import io
import secrets
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

from haql_qc.loader import Row
from haql_qc.schema import Severity

from haql_rrc import cli as cli_mod
from haql_rrc.columnmap import map_rrc_columns
from haql_rrc.demo import HEADERS, write_demo
from haql_rrc.domain.calendar import (
    DeadlineKind,
    RRCDeadline,
    deadline_for,
)
from haql_rrc.domain.forms import FORM_REGISTRY
from haql_rrc.fines import estimate_exposure, format_exposure, total_exposure
from haql_rrc.htmlreport import render_html
from haql_rrc.rules import (
    RRCColumns,
    rrc001_missing_operator,
    rrc002_operator_mismatch,
    rrc003_oil_codes,
    rrc004_gas_codes,
    rrc007_volume_without_code,
    rrc008_flare_remark_missing,
    rrc009_district_missing,
    rrc010_district_out_of_range,
    run_rrc_rules,
)


def row(
    line: int,
    *,
    well: str | None = "W1",
    op: str = "12345",
    dist: str = "3",
    oil_code: str = "",
    oil_vol: str = "",
    gas_code: str = "",
    gas_vol: str = "",
    remarks: str = "",
    extra: dict[str, str] | None = None,
) -> Row:
    """A valence-neutral PR row; valence columns are empty so a rule that
    fires does so because of the column under test, not a side effect."""
    raw: dict[str, str] = {
        "LEASE_NO": well or "",
        "PROD_DATE": "2026-05-31",
        "O_G_P": "O",
        "ON_HAND_BEGIN": "",
        "OIL_PROD": "",
        "OIL_DISP": oil_vol,
        "OIL_DISP_CODE": oil_code,
        "GAS_PROD": "",
        "GAS_DISP": gas_vol,
        "GAS_DISP_CODE": gas_code,
        "REMARKS": remarks,
        "CORRECTED": "",
        "OPERATOR_NO": op,
        "DISTRICT_NO": dist,
    }
    if extra:
        raw.update(extra)
    values: dict[str, float | None] = {}
    for k, v in raw.items():
        try:
            values[k] = float(v)
        except (TypeError, ValueError):
            values[k] = None
    return Row(line=line, raw=raw, well_id=well or None,
               date="2026-05-31", values=values)


ALL = RRCColumns(
    operator="OPERATOR_NO",
    district="DISTRICT_NO",
    oil_code="OIL_DISP_CODE",
    oil_volume="OIL_DISP",
    gas_code="GAS_DISP_CODE",
    gas_volume="GAS_DISP",
    remarks="REMARKS",
    corrected="CORRECTED",
)


def ids_of(issues) -> list[str]:
    return [i.rule_id for i in issues]


class TestCalendar(unittest.TestCase):
    def test_pr_may_2026_due_june_30(self) -> None:
        d = deadline_for(FORM_REGISTRY["PR"], date(2026, 5, 1))
        self.assertEqual(d.form_id, "PR")
        self.assertEqual(d.due, date(2026, 6, 30))
        self.assertTrue(d.noon_cst)

    def test_pr_december_rolls_into_next_year(self) -> None:
        d = deadline_for(FORM_REGISTRY["PR"], date(2026, 12, 1))
        self.assertEqual(d.due, date(2027, 1, 31))

    def test_pr_leap_year_end_of_february(self) -> None:
        d = deadline_for(FORM_REGISTRY["PR"], date(2028, 1, 1))
        self.assertEqual(d.due, date(2028, 2, 29))

    def test_last_working_day_following(self) -> None:
        # P-1B for Dec 2026 production: last working day of January 2027.
        # 2027-01-31 is a Sunday, so it backs off to Friday Jan 29.
        d = deadline_for(_StubForm("P-1B"), date(2026, 12, 1))
        self.assertEqual(d.kind, DeadlineKind.LAST_WORKING_DAY_FOLLOWING)
        self.assertNotIn(d.due.weekday(), (5, 6))
        self.assertEqual(d.due, date(2027, 1, 29))

    def test_first_working_day_prior(self) -> None:
        # G-10 for effective month May 2026 is due first working day of April.
        d = deadline_for(_StubForm("G-10"), date(2026, 5, 1))
        self.assertEqual(d.due, date(2026, 4, 1))  # Wed 2026-04-01

    def test_last_working_day_inclusive_when_weekday(self) -> None:
        # June 2026 ends on Tue 2026-06-30, a working day: P-1B for May 2026
        # production must not back off to the 29th.
        d = deadline_for(_StubForm("P-1B"), date(2026, 5, 1))
        self.assertEqual(d.due, date(2026, 6, 30))

    def test_first_working_day_inclusive_when_weekday(self) -> None:
        # May 2026 starts on a Friday: G-10 for June 2026 is due 2026-05-01
        # itself, not bumped to the 4th.
        d = deadline_for(_StubForm("G-10"), date(2026, 6, 1))
        self.assertEqual(d.due, date(2026, 5, 1))

    def test_days_remaining_explicit_today(self) -> None:
        d = RRCDeadline("PR", date(2026, 5, 1), date(2026, 6, 30))
        self.assertEqual(d.days_remaining(date(2026, 6, 20)), 10)
        self.assertEqual(d.days_remaining(date(2026, 6, 30)), 0)
        self.assertEqual(d.days_remaining(date(2026, 7, 1)), -1)

    def test_deadline_defaults_known(self) -> None:
        for form_id in ("PR", "T-1", "P-1B", "G-10", "W-10"):
            self.assertIsNotNone(
                deadline_for(_StubForm(form_id), date(2026, 5, 1)).due, form_id,
            )

    def test_unknown_form_rejected(self) -> None:
        with self.assertRaises(ValueError):
            deadline_for(_StubForm("NOPE"), date(2026, 5, 1))


class TestColumnMap(unittest.TestCase):
    def test_full_pr_header_maps(self) -> None:
        rrc = map_rrc_columns(HEADERS)
        self.assertEqual(rrc.operator, "OPERATOR_NO")
        self.assertEqual(rrc.district, "DISTRICT_NO")
        self.assertEqual(rrc.oil_code, "OIL_DISP_CODE")
        self.assertEqual(rrc.oil_volume, "OIL_DISP")
        self.assertEqual(rrc.gas_code, "GAS_DISP_CODE")
        self.assertEqual(rrc.gas_volume, "GAS_DISP")
        self.assertEqual(rrc.remarks, "REMARKS")

    def test_plain_disposition_code_becomes_oil(self) -> None:
        rrc = map_rrc_columns(["OPERATOR_NO", "DISPOSITION_CODE", "GAS_DISP_CODE"])
        self.assertEqual(rrc.oil_code, "DISPOSITION_CODE")
        self.assertEqual(rrc.gas_code, "GAS_DISP_CODE")

    def test_shared_disposition_code_falls_to_oil_when_gas_present(self) -> None:
        rrc = map_rrc_columns([
            "OIL_DISP_CODE", "GAS_DISP_CODE", "DISPOSITION_CODE", "DISP_CODE",
        ])
        # The unqualified one is only used if the role is still free.
        self.assertEqual(rrc.oil_code, "OIL_DISP_CODE")
        self.assertEqual(rrc.gas_code, "GAS_DISP_CODE")

    def test_on_hand_volume_not_claimed_as_disposition(self) -> None:
        rrc = map_rrc_columns(["OPERATOR_NO", "OIL_DISP", "ON_HAND_BEGIN"])
        self.assertEqual(rrc.oil_volume, "OIL_DISP")

    def test_nothing_guessed_from_garbage(self) -> None:
        rrc = map_rrc_columns(["A", "B", "C"])
        self.assertIsNone(rrc.operator)
        self.assertIsNone(rrc.oil_code)


class TestRules(unittest.TestCase):
    def test_missing_operator_fires_and_reports_row(self) -> None:
        issues = rrc001_missing_operator(
            [row(2, op=""), row(3, op="12345"), row(4, op="")], ALL)
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(i.rule_id == "RRC001_MISSING_OPERATOR" for i in issues))
        self.assertEqual(issues[0].source_row, 2)

    def test_operator_mismatch_reports_each_operator(self) -> None:
        issues = rrc002_operator_mismatch(
            [row(2, op="111"), row(3, op="222"), row(4, op="222")], ALL)
        self.assertEqual(len(issues), 2)
        self.assertEqual(issues[0].context["occurrences"], 2)

    def test_single_operator_is_clean(self) -> None:
        self.assertEqual(
            rrc002_operator_mismatch(
                [row(2, op="111"), row(3, op="111")], ALL), [])

    def test_oil_code_not_integer(self) -> None:
        issues = rrc003_oil_codes([row(2, oil_code="XX")], ALL)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].rule_id, "RRC003_OIL_UNPARSEABLE_OR_UNKNOWN_CODE")
        self.assertEqual(issues[0].severity, Severity.HIGH)

    def test_oil_code_unknown(self) -> None:
        issues = rrc003_oil_codes([row(2, oil_code="99", oil_vol="90")], ALL)
        highs = [i for i in issues if i.severity == Severity.HIGH]
        self.assertEqual(len(highs), 1)

    def test_oil_code_valid_with_volume_is_clean(self) -> None:
        self.assertEqual(
            rrc003_oil_codes([row(2, oil_code="1", oil_vol="120")], ALL), [])

    def test_gas_legacy_code_flagged_medium(self) -> None:
        issues = rrc004_gas_codes(
            [row(2, gas_code="4")], ALL, production_period=date(2026, 5, 1))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, Severity.MEDIUM)

    def test_gas_code_no_volume_low(self) -> None:
        issues = rrc004_gas_codes([row(2, gas_code="3", gas_vol="")], ALL)
        self.assertTrue(any(i.severity == Severity.LOW for i in issues))

    def test_volume_without_code(self) -> None:
        issues = rrc007_volume_without_code(
            [row(2, oil_vol="210", oil_code="")], ALL)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].rule_id, "RRC007_VOLUME_WITHOUT_CODE")
        self.assertEqual(issues[0].severity, Severity.MEDIUM)

    def test_zero_volume_is_not_an_orphan(self) -> None:
        self.assertEqual(
            rrc007_volume_without_code([row(2, oil_vol="0", oil_code="")], ALL), [])

    def test_flare_requires_remark(self) -> None:
        missing = rrc008_flare_remark_missing([row(2, gas_code="10")], ALL)
        self.assertEqual(len(missing), 1)
        with_ok = rrc008_flare_remark_missing(
            [row(3, gas_code="10", remarks="EX")], ALL)
        self.assertEqual(with_ok, [])

    def test_district_missing(self) -> None:
        issues = rrc009_district_missing([row(2, dist="")], ALL)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].rule_id, "RRC009_DISTRICT_MISSING")

    def test_district_out_of_range(self) -> None:
        issues = rrc010_district_out_of_range([row(2, dist="13")], ALL)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, Severity.HIGH)

    def test_rules_silent_when_role_unmapped(self) -> None:
        empty = RRCColumns()
        self.assertEqual(rrc001_missing_operator([row(2, op="")], empty), [])
        self.assertEqual(rrc002_operator_mismatch(
            [row(2, op="1"), row(3, op="2")], empty), [])
        self.assertEqual(rrc003_oil_codes([row(2, oil_code="99")], empty), [])

    def test_run_rrc_rules_unknown_rule_rejected(self) -> None:
        with self.assertRaises(KeyError):
            run_rrc_rules([row(2)], ALL, rule_ids=["RRC999"])

    def test_run_rrc_rules_filters_only_rrc_layer(self) -> None:
        issues = run_rrc_rules(
            [row(2, op=""), row(3, op="1", dist="13")], ALL,
            rule_ids=["RRC001_MISSING_OPERATOR"])
        self.assertEqual(ids_of(issues), ["RRC001_MISSING_OPERATOR"])


class TestFines(unittest.TestCase):
    def _issues(self) -> list:
        return [
            rrc001_missing_operator([row(2, op="")], ALL)[0],
            rrc001_missing_operator([row(3, op="")], ALL)[0],
            rrc002_operator_mismatch([row(4, op="1"), row(5, op="2")], ALL)[0],
            rrc007_volume_without_code([row(6, oil_vol="5", oil_code="")], ALL)[0],
        ]

    def test_zero_rate_means_no_quantified_exposure(self) -> None:
        exposures = estimate_exposure(self._issues(), fine_rate=0.0)
        self.assertFalse(any(e.quantified for e in exposures))
        self.assertEqual(total_exposure(exposures), 0.0)
        self.assertIn("no dollar amounts asserted", format_exposure(exposures))

    def test_rate_weights_by_severity(self) -> None:
        exposures = estimate_exposure(self._issues(), fine_rate=100.0)
        by_rule = {e.rule_id: e for e in exposures}
        # RRC001 is HIGH (weight 1.0) x 2 findings -> $200
        self.assertEqual(by_rule["RRC001_MISSING_OPERATOR"].amount, 200.0)
        # RRC002 one HIGH finding -> $100
        self.assertEqual(by_rule["RRC002_OPERATOR_MISMATCH"].amount, 100.0)
        # RRC007 is MEDIUM (weight 0.5) -> $50
        self.assertEqual(by_rule["RRC007_VOLUME_WITHOUT_CODE"].amount, 50.0)
        self.assertEqual(total_exposure(exposures), 350.0)

    def test_qa_layer_rules_never_priced(self) -> None:
        from haql_qc.schema import Issue
        qc = [Issue(
            rule_id="QC003_UNPARSEABLE_NUMBER", well_id="W", date=None,
            severity=Severity.HIGH, message="x", source_row=2)]
        exposures = estimate_exposure(qc, fine_rate=500.0)
        self.assertEqual(exposures, [])


class TestHTMLReport(unittest.TestCase):
    def test_page_is_self_contained_and_renders(self) -> None:
        issues = rrc001_missing_operator([row(2, op="")], ALL)
        audit = _audit(issues)
        html = render_html(
            audit,
            rrc_columns={"operator": "OPERATOR_NO"},
            deadline=RRCDeadline("PR", date(2026, 5, 1), date(2026, 6, 30)),
            fines=estimate_exposure(issues, fine_rate=50.0),
        )
        self.assertIn("<!doctype html>", html)
        self.assertIn("RRC001_MISSING_OPERATOR", html)
        self.assertIn("Total ~$50.00", html)
        # no remote asset URLs: page must render offline
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)


class TestCLI(unittest.TestCase):
    def _run(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_mod.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_demo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "demo_pr.csv"
            write_demo(csv_path)
            code, text, _err = self._run([
                str(csv_path), "--month", "2026-05", "--no-open",
                "--report", str(Path(tmp) / "rrc-audit.json"),
            ])
            self.assertEqual(code, 0)
            self.assertIn("PR due 2026-06-30", text)
            self.assertIn("rows=10 leases=10 issues=9", text)
            self.assertTrue((Path(tmp) / "rrc-audit.json").exists())

    def test_rule_filter_demo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "demo_pr.csv"
            write_demo(csv_path)
            code, text, _err = self._run([
                str(csv_path), "--no-open", "--rule", "RRC001_MISSING_OPERATOR",
            ])
            self.assertEqual(code, 0)
            self.assertIn("RRC001_MISSING_OPERATOR", text)
            self.assertNotIn("RRC002_OPERATOR_MISMATCH", text)

    def test_unknown_rule_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "demo_pr.csv"
            write_demo(csv_path)
            code, _out, err = self._run(
                [str(csv_path), "--no-open", "--rule", "RRC999"])
            self.assertEqual(code, 2)
            self.assertIn("unknown rule(s)", err)

    def test_bad_month_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "demo_pr.csv"
            write_demo(csv_path)
            code, _out, err = self._run(
                [str(csv_path), "--no-open", "--month", "2026-13"])
            self.assertEqual(code, 2)
            self.assertIn("bad --month", err)

    def test_text_column_suppresses_qc003(self) -> None:
        # A single sparse text remark previously tripped QC003_UNPARSEABLE_NUMBER.
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "sparse_remark.csv"
            csv_path.write_text(
                "LEASE_NO,PROD_DATE,REMARKS,OPERATOR_NO,DISTRICT_NO\n"
                "W1,2026-05-31,EX,12345,3\n",
                encoding="utf-8")
            code, text, _err = self._run([str(csv_path), "--no-open"])
            self.assertEqual(code, 0)
            self.assertNotIn("QC003", text)

    def test_fine_rate_in_footer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "demo_pr.csv"
            write_demo(csv_path)
            code, text, _err = self._run(
                [str(csv_path), "--no-open", "--fine-rate", "500"])
            self.assertEqual(code, 0)
            self.assertIn("operator-supplied", text)
            self.assertIn("exposure", text)


class TestInteractiveLicenseActivation(unittest.TestCase):
    """First-run activation: same flow as haql-qc, gated on a real TTY."""

    SEED = b"\x5a" * 32
    CSV = (
        "LEASE_NO,PROD_DATE,OPERATOR_NO,DISTRICT_NO,REMARKS\n"
        "W1,2026-05-31,12345,3,\n"
    )

    def _run(self, argv: list[str]) -> tuple[int, str, str]:
        import io as _io
        from contextlib import redirect_stderr, redirect_stdout

        out, err = _io.StringIO(), _io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_mod.main(argv)
        return code, out.getvalue(), err.getvalue()

    def _patched_license_env(self) -> "object":
        import contextlib
        import os
        import unittest.mock as mock

        from haql_qc import licensing

        saved = {}
        for k in ("HAQL_LICENSE", "HAQL_LICENSE_FILE"):
            saved[k] = os.environ.get(k)
            os.environ.pop(k, None)

        @contextlib.contextmanager
        def _ctx():
            root = tempfile.TemporaryDirectory()
            patched = tuple(Path(root.name) / f"license_{i}.key" for i in range(2))
            try:
                with mock.patch.object(
                    licensing, "DEFAULT_LICENSE_PATHS", patched
                ), mock.patch.object(
                    licensing, "EMBEDDED_PUBLIC_KEY", _license_public_key(self.SEED)
                ):
                    yield patched
            finally:
                root.cleanup()
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

        return _ctx()

    @staticmethod
    def _fake_tty(text: str) -> "object":
        import contextlib
        import unittest.mock as mock

        @contextlib.contextmanager
        def _ctx():
            stdin = mock.Mock()
            stdin.isatty.return_value = True
            with mock.patch("haql_rrc.cli.sys.stdin", stdin), mock.patch(
                "haql_rrc.cli.input", side_effect=[text]
            ):
                yield

        return _ctx()

    def _token(self, **over) -> str:
        from tests.test_licensing import good_payload, mint

        over.setdefault("lic_id", secrets.token_hex(16))
        over.setdefault("nonce", secrets.token_hex(16))
        return mint(good_payload(**over), seed=self.SEED)

    def test_first_run_prompts_and_saves_pasted_key(self) -> None:
        with self._patched_license_env() as default_paths, self._fake_tty(
            self._token()
        ):
            code, output, _err = self._run([self._csv(), "--no-open"])
            self.assertEqual(code, 0, output)
            self.assertIn("License saved", output)
            self.assertTrue(default_paths[0].exists())
            self.assertTrue(
                default_paths[0].read_text(encoding="utf-8").startswith("HAQL2.")
            )

    def test_entering_an_invalid_key_is_rejected_and_still_runs(self) -> None:
        with self._patched_license_env() as default_paths, self._fake_tty(
            "HAQL1.junk.garbage"
        ):
            code, output, _err = self._run([self._csv(), "--no-open"])
            self.assertEqual(code, 0, output)
            self.assertIn("rejected", output)
            self.assertFalse(default_paths[0].exists())

    def test_pressing_enter_continues_in_evaluation_mode(self) -> None:
        with self._patched_license_env() as default_paths, self._fake_tty(""):
            code, output, _err = self._run([self._csv(), "--no-open"])
            self.assertEqual(code, 0, output)
            self.assertIn("evaluation mode", output)
            self.assertFalse(default_paths[0].exists())

    def test_non_interactive_flags_suppress_the_prompt(self) -> None:
        import unittest.mock as mock

        with self._patched_license_env() as default_paths, mock.patch(
            "haql_rrc.cli.sys.stdin", mock.Mock(isatty=lambda: True)
        ), mock.patch(
            "haql_rrc.cli.input",
            side_effect=AssertionError("must not prompt with --non-interactive"),
        ):
            code, output, _err = self._run(
                [self._csv(), "--no-open", "--non-interactive"]
            )
            self.assertEqual(code, 0, output)
            self.assertNotIn("Paste your license", output)
            self.assertFalse(default_paths[0].exists())

    def test_non_tty_never_prompts(self) -> None:
        import unittest.mock as mock

        with self._patched_license_env() as default_paths, mock.patch(
            "haql_rrc.cli.sys.stdin", mock.Mock(isatty=lambda: False)
        ), mock.patch(
            "haql_rrc.cli.input",
            side_effect=AssertionError("must not prompt on a non-TTY"),
        ):
            code, output, _err = self._run([self._csv(), "--no-open"])
            self.assertEqual(code, 0, output)
            self.assertNotIn("Paste your license", output)
            self.assertFalse(default_paths[0].exists())

    def test_require_license_blocks_without_one(self) -> None:
        import unittest.mock as mock

        with self._patched_license_env(), mock.patch(
            "haql_rrc.cli.sys.stdin", mock.Mock(isatty=lambda: False)
        ):
            code, _out, err = self._run(
                [self._csv(), "--no-open", "--require-license"])
            self.assertEqual(code, 3)
            self.assertIn("license required", err)

    def test_require_license_allows_a_valid_one(self) -> None:
        with self._patched_license_env() as default_paths, self._fake_tty(
            self._token()
        ):
            code, output, _err = self._run(
                [self._csv(), "--no-open", "--require-license"])
            self.assertEqual(code, 0, output)
            self.assertTrue(default_paths[0].exists())

    def _csv(self) -> str:
        import os

        d = tempfile.mkdtemp()
        p = Path(d) / "pr.csv"
        p.write_text(self.CSV, encoding="utf-8")
        self.addCleanup(
            lambda: shutil.rmtree(d, ignore_errors=True)
            if os.path.exists(d)
            else None
        )
        return str(p)


def _license_public_key(seed: bytes) -> bytes:
    from tests.test_licensing import public_key

    return public_key(seed)


def _audit(issues) -> "object":
    import hashlib

    from haql_qc.schema import AuditReport
    return AuditReport(
        tool="haql-rrc",
        tool_version="t",
        input_path="/tmp/x.csv",
        input_sha256=hashlib.sha256(b"x").hexdigest(),
        run_started="2026-01-01T00:00:00+00:00",
        issues=issues,
    )


class _StubForm:
    """Minimal FormSpec stand-in: deadline_for only reads ``form_id``."""

    form_id: str

    def __init__(self, form_id: str) -> None:
        self.form_id = form_id


if __name__ == "__main__":
    unittest.main()