"""RRC form field model.

Built strict from the published RRC form layouts. The forms covered here are
the ones a small operator actually touches monthly:

* ``PR``   — Monthly Production Report. One per district, filed by the last
             day of the month following the production month.
* ``P-5``  — Organization Report / financial assurance. Filed on change of
             entity details; carries the operator number quoted on every PR.
* ``H-15`` — Well test / status report tied to Statewide Rule 15 inactivity
             compliance.

The field list below is NOT a guess at abstract "oil and gas form fields". It
is transcribed from the RRC Form PR layout: columns 1-12 as printed, plus the
identification and certification block. Where the source uses a printed
header ("On hand, beginning of month"), the column label preserves it.

This module asserts only what the RRC publishes about the form's own layout.
It makes no claim about penalty schedules; see ``calendar.py`` for the
deadline notes and mark every dollar figure as needing verification.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

RRC_SOURCE_NAMES = {
    "PR": "rrc.texas.gov — Form PR, Monthly Production Report",
    "P-5": "rrc.texas.gov — Section A, P-5 Organizational Report & Financial Assurance",
    "H-15": "rrc.texas.gov — Statewide Rule 15 (Form H-15 well test)",
}


class FieldKind(str, Enum):
    IDENT = "ident"        # operator / lease / well identifier
    VOLUME = "volume"      # numeric production or disposition volume
    CODE = "code"          # RRC disposition code (integer, printed on form)
    FLAG = "flag"          # printed checkbox (e.g. "Corrected Report")
    TEXT = "text"          # free text (lease name, formation)
    DATE = "date"          # production month / year
    CERT = "cert"          # certification block (signature, phone, title)


@dataclass(frozen=True)
class FieldSpec:
    """A single printed field on an RRC form."""

    name: str
    kind: FieldKind
    required: bool = True
    note: str | None = None


@dataclass(frozen=True)
class FormSpec:
    """A form as printed. ``fields`` are the columns in printed order."""

    form_id: str
    title: str
    cycle: str
    fields: tuple[FieldSpec, ...] = ()
    """Printable note for the report / UI."""

    note: str | None = None
    """Source citations attached to every report so the origin is traceable."""

    sources: tuple[str, ...] = ()

    def field_names(self) -> list[str]:
        return [f.name for f in self.fields]


FORM_REGISTRY: dict[str, FormSpec] = {}


def _register(f: FormSpec) -> FormSpec:
    FORM_REGISTRY[f.form_id] = f
    return f


_register(FormSpec(
    form_id="PR",
    title="Monthly Production Report",
    cycle="Monthly — due the last day of the month following the production "
           "month",
    note="One PR per RRC district, fields listed alphabetically. Oil in whole "
         "barrels, gas in MCF.",
    sources=(RRC_SOURCE_NAMES["PR"],),
    fields=(
        FieldSpec("O/G/P", FieldKind.FLAG, note="Oil / Gas / Pending"),
        FieldSpec("RRC Identifier (Lease/Gas ID/Drill Permit/API#)", FieldKind.IDENT),
        FieldSpec(
            "Commingling Permit # or LSE Total (T)",
            FieldKind.TEXT,
            required=False,
        ),
        FieldSpec("On hand, beginning of month", FieldKind.VOLUME, required=False),
        FieldSpec("Production", FieldKind.VOLUME),
        FieldSpec("Disposition Volume", FieldKind.VOLUME),
        FieldSpec("Disposition Code", FieldKind.CODE),
        FieldSpec("On hand, end of month", FieldKind.VOLUME, required=False),
        FieldSpec("Formation Production", FieldKind.VOLUME, required=False),
        FieldSpec("Formation Disposition Volume", FieldKind.VOLUME, required=False),
        FieldSpec("Formation Disposition Code", FieldKind.CODE, required=False),
        FieldSpec("P-5 Operator No.", FieldKind.IDENT),
        FieldSpec("RRC District No.", FieldKind.TEXT),
        FieldSpec("Production Month/Year", FieldKind.DATE),
        FieldSpec("Corrected Report", FieldKind.FLAG, required=False,
                  note="Fill in the circle only when correcting a previously "
                       "filed month; list only the leases being corrected."),
        FieldSpec("Certification", FieldKind.CERT),
    ),
))


_register(FormSpec(
    form_id="P-5",
    title="Organization Report",
    cycle="On change of entity details; annual financial assurance on renewal",
    note="The PR form quotes the P-5 operator number; a validator can confirm "
         "the number is present and well-formed, but cannot validate it "
         "against RRC records offline.",
    sources=(RRC_SOURCE_NAMES["P-5"],),
    fields=(
        FieldSpec("Operator Name", FieldKind.TEXT),
        FieldSpec("P-5 Operator No.", FieldKind.IDENT),
        FieldSpec(
            "Financial Assurance",
            FieldKind.TEXT,
            note="Bond / letter of credit / cash deposit",
        ),
        FieldSpec("Filing Fee", FieldKind.VOLUME, required=False),
    ),
))


_register(FormSpec(
    form_id="H-15",
    title="Well Test / Rule 15 Well Status",
    cycle="As required by Statewide Rule 15 for inactive wells",
    note="Fluid level or hydraulic pressure test filed with the appropriate "
         "fee for wells that qualify for the Rule 15 abeyance option.",
    sources=(RRC_SOURCE_NAMES["H-15"],),
    fields=(
        FieldSpec("API Number", FieldKind.IDENT),
        FieldSpec("Test Date", FieldKind.DATE),
        FieldSpec("Test Type", FieldKind.TEXT),
    ),
))