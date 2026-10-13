"""``haql-rrc demo``: a synthetic PR-shaped file to see the tool end to end.

The specimen is deliberately a *filing-shaped* file, not a production-shaped
one: a PR export divides on-hand stock from disposition code and volume and
carries the P-5 operator and district up front. Rows exercise the filing rules
(operator missing / mismatched, an unknowable oil disposition code, gas code
legacy ``4``, a flare code with no AR/AE/EP/EX remark, district out of range, a
disposition volume with no code, a code with no volume) plus a couple of plain
QC-layer issues (a shut-in claiming production).

Nothing in the specimen asserts a real operator or a real lease: identifiers
are synthetic and the file is generated, so a demo cannot collide with a real
accounting system.
"""

from __future__ import annotations

import csv
from pathlib import Path

DEMO_ROWS = [
    # (lease, date, oig, on_hand_b, oil_prod, oil_disp, oil_code,
    #  gas_prod, gas_disp, gas_code, remarks, corrected, operator, district)
    ("LE-0001", "2026-05-31", "O", "120", "0", "120", "1",
     "", "", "", "", "", "12345", "3"),   # pipeline beat
    ("LE-0002", "2026-05-31", "G", "0", "0", "0", "",
     "4100", "4100", "3", "", "", "12345", "3"),  # gas sales
    ("LE-0003", "2026-05-31", "O", "15", "40", "55", "8",
     "", "", "", "", "", "12345", "3"),   # skim liquid hydrocarbons
    ("LE-0004", "2026-05-31", "O", "0", "210", "0", "",
     "", "", "", "", "", "12345", "3"),   # oil produced, no disp, no code
    ("LE-0005", "2026-05-31", "O", "8", "93", "0", "",
     "900", "900", "10", "EX", "", "12345", "3"),  # flared, remark ok
    ("LE-0006", "2026-05-31", "O", "0", "0", "0", "",
     "0", "0", "4", "", "", "12345", "3"),  # legacy gas code 4
    ("LE-0007", "2026-05-31", "G", "0", "0", "0", "",
     "1750", "0", "3", "", "", "", "3"),   # missing operator
    ("LE-0008", "2026-05-31", "O", "20", "70", "90", "99",
     "", "", "", "", "", "12345", "3"),   # unknown oil code 99
    ("LE-0009", "2026-05-31", "G", "0", "0", "0", "",
     "2200", "0", "7", "", "", "54321", "13"),  # mismatched op + district
    ("LE-0010", "2026-05-31", "O", "0", "30", "0", "",
     "0", "0", "", "", "", "12345", "3"),  # gas code blank, zero gas -> fine
]

HEADERS = [
    "LEASE_NO", "PROD_DATE", "O_G_P", "ON_HAND_BEGIN", "OIL_PROD",
    "OIL_DISP", "OIL_DISP_CODE", "GAS_PROD", "GAS_DISP", "GAS_DISP_CODE",
    "REMARKS", "CORRECTED", "OPERATOR_NO", "DISTRICT_NO",
]


def write_demo(path: str | Path | None = None) -> Path:
    """Write the synthetic specimen to ``path`` (default ``demo_pr.csv``)."""
    out = Path(path or "demo_pr.csv")
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADERS)
        writer.writerows(DEMO_ROWS)
    return out