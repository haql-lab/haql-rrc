"""Benchmark gate for haql-rrc.

Small, single-process, stdlib-only: generate a PR-shaped CSV, run the full
pipeline, assert it stays inside the documented budget. The budgets are
regression fences calibrated to the shared pure-Python 3.9 loader, not
aspirational targets:

* 15,000 rows (a well-populated district) — ~5 s on a laptop.
* 1,000,000 rows (an upper bound anyone would ever legally file) — a
  minutes-scale stress tier, using bounded memory.

The loader is streaming; the rule layer is single pass over the row list, so
memory stays roughly linear in the number of *distinct* wells, not rows.
"""

from __future__ import annotations

import csv
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from haql_rrc.cli import main as cli_main

BUDGETS = {
    "15k rows": (15_000, 12.0),
    "1M rows": (1_000_000, 900.0),
}


def _write_pr(path: Path, rows: int) -> None:
    headers = [
        "LEASE_NO", "PROD_DATE", "O_G_P", "ON_HAND_BEGIN", "OIL_PROD",
        "OIL_DISP", "OIL_DISP_CODE", "GAS_PROD", "GAS_DISP", "GAS_DISP_CODE",
        "REMARKS", "CORRECTED", "OPERATOR_NO", "DISTRICT_NO",
    ]
    months_per_well = 30
    wells = max(5, rows // months_per_well)
    well_w = max(5, len(str(wells - 1)))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        for i in range(rows):
            well_idx = i // months_per_well
            month_idx = i % months_per_well
            well = f"LE-{well_idx:0{well_w}d}"
            op = "12345"
            dist = "3"
            oil = (i * 7) % 200
            gas = (i * 11) % 1500
            ocode = "1" if oil else ""
            gcode = "3" if gas else ""
            prod_date = _month_name(month_idx)
            w.writerow([
                well, prod_date, ("O" if i % 2 else "G"), "0", oil,
                oil, ocode, gas, gas, gcode, "", "", op, dist,
            ])


def _month_name(month_idx: int) -> str:
    """A distinct, valid ISO production date per index into a well's history."""
    base_month = 5 + month_idx  # May 2026 onward, one date per month
    year = 2026 + (base_month - 1) // 12
    month = (base_month - 1) % 12 + 1
    return f"{year:04d}-{month:02d}-28"


def benchmark(only: str | None = None) -> int:
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for label, (rows, budget) in BUDGETS.items():
            if only and label != only:
                continue
            csv_path = Path(tmp) / f"bench_{rows}.csv"
            gen_start = time.perf_counter()
            _write_pr(csv_path, rows)
            gen_time = time.perf_counter() - gen_start

            start = time.perf_counter()
            code = cli_main([
                str(csv_path), "--no-open", "--no-deadline",
                "--report", str(Path(tmp) / f"audit_{rows}.json"),
                "--non-interactive",
            ])
            elapsed = time.perf_counter() - start

            status = "ok" if code == 0 and elapsed < budget else "FAIL"
            if status == "FAIL":
                failures += 1
            print(f"{label:<8} rows={rows:>9,} elapsed={elapsed:6.2f}s "
                  f"budget={budget:.1f}s gen={gen_time:6.2f}s {status}")
    if failures:
        print(f"BENCHMARK FAILED: {failures} budget(s) exceeded")
        return 1
    print("BENCHMARK OK")
    return 0


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else None
    raise SystemExit(benchmark(only))