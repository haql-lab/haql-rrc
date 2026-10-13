"""RRC Form PR disposition code tables.

Transcribed from the RRC Form PR instructions dated 01/25/2022 (the version
RRC links today from ``rrc.texas.gov/oil-and-gas/oil-and-gas-forms``):

* Table 1 — oil/condensate disposition codes, entered in Column 8.
* Table 2 — casinghead gas / gas well gas disposition, entered in Column 12.

A few codes are version-sensitive and deliberately NOT asserted:

* Gas code ``4`` ("Vented or flared" with an explanation in REMARKS) was valid
  only for production months **August 2021 and before**. Codes ``10`` (Flared)
  and ``11`` (Vented) replaced it for September 2021 forward. We keep it out of
  the active table and record that fact in ``GAS_LEGACY_NOTES``.
* Gas code ``9`` appears only in a superseded 2020 *proposed* draft and in an
  RRC internal ledger listing — not in the current printed table, so we do not
  assert it.

This module makes no claim about penalty schedules. See ``calendar.py``.
"""

from __future__ import annotations

PR_INSTRUCTIONS_SOURCE = (
    "rrc.texas.gov — Form PR instructions, 01/25/2022, Table 1 & Table 2"
)

OIL_DISPOSITION_CODES: dict[int, str] = {
    0: "Pipeline",
    1: "Truck",
    2: "Tank car or barge",
    3: "Net oil/condensate from commercial tank cleaning — as calculated on "
       "the basis of a shakeout test. Show BS&W as oil/condensate disposition "
       "Code 6. Indicate the name of tank service and/or R-2 facility in "
       "REMARKS on Form PR.",
    4: "Circulating oil/condensate — original movement off lease. File a "
       "notification letter with the appropriate district office and Austin.",
    5: "Lost or stolen — includes loss from fire, leaks, spills, and breaks, "
       "as well as theft. File Form H-8 if more than 5 barrels.",
    6: "Sedimentation — BS&W from commercial tank cleaning. Show net "
       "oil/condensate as oil/condensate disposition Code 3. Indicate the name "
       "of the tank service and/or R-2 facility in REMARKS on Form PR.",
    8: "Skim liquid hydrocarbons — as charged back on Form P-18 by a saltwater "
       "disposal system.",
    71: "Other — change of operator",
    72: "Other — road oil use",
    73: "Other — lease use",
    74: "Other — production lost to formation",
    75: "Other — Provide an explanation in REMARKS on Form PR.",
}

GAS_DISPOSITION_CODES: dict[int, str] = {
    1: "Lease or field fuel use — gas used or given to others for field "
       "operations including lease drilling fuel, compressor fuel, etc.",
    2: "Transmission line — gas delivered to a transmission line that will not "
       "be processed further before ultimate use, including gas used for "
       "industrial purposes, irrigation, or refinery fuel, etc.",
    3: "Processing plant — total gas delivered to a gas processing plant (any "
       "plant or facility reported on Form R-3). Do not report the \"plant "
       "breakdown\" of the gas on Form PR.",
    5: "Gas lift — gas you use, sell, or give to others directly for gas lift. "
       "Do not include gas delivered to pressure maintenance or processing "
       "plants even though it is ultimately used for gas lift.",
    6: "Repressure or pressure maintenance — gas delivered to a system or "
       "plant that does not extract liquid hydrocarbons. That system or plant "
       "will report on Form R-7. (A pressure maintenance plant or system that "
       "does extract liquid hydrocarbons must file Form R-3. If gas is "
       "delivered to a plant or system that recovers liquid hydrocarbons, use "
       "casinghead gas/gas well gas disposition Code 3 even though the gas may "
       "ultimately be injected for pressure maintenance.)",
    7: "Carbon black — gas delivered to a carbon black plant.",
    8: "Underground storage — gas injected directly into a storage reservoir.",
    10: "Flared — Remarks AR = Authorized by Rule; AE = Authorized by "
        "Exception; EP = Exception Pending; and EX - Exempt.",
    11: "Vented — Remarks AR = Authorized by Rule; AE = Authorized by "
        "Exception; EP = Exception Pending; and EX - Exempt.",
}

GAS_LEGACY_NOTES: dict[int, str] = {
    4: "Vented or flared — valid only for production months on or before "
       "August 2021 (originals and corrections). Replaced by codes 10/11 for "
       "September 2021 forward.",
}
"""Codes found in earlier revisions of the instructions but not valid today."""

OIL_SOURCE: str = PR_INSTRUCTIONS_SOURCE + " (Table 1)"
GAS_SOURCE: str = PR_INSTRUCTIONS_SOURCE + " (Table 2)"