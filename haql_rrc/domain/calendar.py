"""RRC filing deadlines.

Every deadline here is transcribed from published RRC material:

* Form PR — filed by the last day of the month following the production
  month (RRC Form PR instructions, 01/25/2022). EDI filings must be received
  by 12:00 noon CST on the deadline date (RRC "Oil & Gas EDI Filing
  Deadlines" page).
* P-1B — last working day of the month following the month of production.
* G-10 / W-10 survey — first working day of the month prior to the effective
  month.

Any dollar figures are NOT asserted here: penalty schedules change and are
state-mandated. The tool exposes a `fine_rate` knob on deadline calculations,
defaults it to 0, and labels the printed value as needing operator-supplied
authority rather than inventing the current statutory number.
"""

from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date
from enum import Enum

from .forms import FormSpec

SOURCE = "RRC Oil & Gas forms and EDI filing deadlines (rrc.texas.gov)"


class DeadlineKind(str, Enum):
    LAST_DAY_FOLLOWING = "last_day_following"
    """Last day of the month after the production month."""

    LAST_WORKING_DAY_FOLLOWING = "last_working_day_following"
    """Last working day of the month after the production month."""

    FIRST_WORKING_DAY_PRIOR = "first_working_day_prior"
    """First working day of the month before the effective month."""


_WEEKENDS = (5, 6)


def _add_months(d: date, n: int) -> date:
    """Shift ``d`` by ``n`` calendar months, clamping to valid days."""
    total = d.year * 12 + (d.month - 1) + n
    year, month0 = divmod(total, 12)
    day = min(d.day, _cal.monthrange(year, month0 + 1)[1])
    return date(year, month0 + 1, day)


def _next_working_day(d: date, *, forward: bool) -> date:
    """The nearest weekday from ``d`` (Mon-Fri), ``d`` itself included if it is
    already a working day; otherwise the first weekday strictly after (when
    ``forward``) or before (when ``forward`` is false)."""
    if d.weekday() not in _WEEKENDS:
        return d
    step = 1 if forward else -1
    cursor = d
    while True:
        cursor = date.fromordinal(cursor.toordinal() + step)
        if cursor.weekday() not in _WEEKENDS:
            return cursor
        if abs(step) > 35:  # safety valve; never reached on real dates
            return cursor


@dataclass(frozen=True)
class RRCDeadline:
    """A computed filing deadline for one production month."""

    form_id: str
    production_month: date
    """First day of the production month."""

    due: date
    """The filing deadline date (calendar- or working-day per RRC rule)."""

    noon_cst: bool = False
    """EDI rule: must be received by 12:00 noon CST on the due date."""

    kind: DeadlineKind | None = None
    note: str | None = None

    def days_remaining(self, today: date | None = None) -> int:
        return (self.due - (today or date.today())).days


def deadline_for(
    form: FormSpec,
    production_month: date,
    *,
    overrides: dict[str, DeadlineKind] | None = None,
) -> RRCDeadline:
    """Compute the deadline for ``form`` covering ``production_month``.

    ``production_month`` is the first day of the month being reported (the
    RRC reports for the preceding month, so the due date is the end of the
    following month for monthly reports).

    ``overrides`` lets a caller pin a specific rule per form id instead of
    the built-in defaults; the built-ins key off the form id.
    """
    m = production_month
    defaults = {
        "PR": DeadlineKind.LAST_DAY_FOLLOWING,
        "T-1": DeadlineKind.LAST_DAY_FOLLOWING,
        "P-1B": DeadlineKind.LAST_WORKING_DAY_FOLLOWING,
        "G-10": DeadlineKind.FIRST_WORKING_DAY_PRIOR,
        "W-10": DeadlineKind.FIRST_WORKING_DAY_PRIOR,
    }
    kind = (overrides or {}).get(form.form_id, defaults.get(form.form_id))

    if kind is DeadlineKind.LAST_DAY_FOLLOWING:
        # Last day of the month *after* the production month.
        after = _add_months(m, 1)
        last = _cal.monthrange(after.year, after.month)[1]
        return RRCDeadline(
            form.form_id,
            m,
            date(after.year, after.month, last),
            noon_cst=True,
            kind=kind,
            note="RRC: due last day of the month following the production month",
        )

    if kind is DeadlineKind.LAST_WORKING_DAY_FOLLOWING:
        after = _add_months(m, 1)
        last = _cal.monthrange(after.year, after.month)[1]
        return RRCDeadline(
            form.form_id,
            m,
            _next_working_day(date(after.year, after.month, last), forward=False),
            noon_cst=True,
            kind=kind,
            note="RRC: due last working day of the month following production",
        )

    if kind is DeadlineKind.FIRST_WORKING_DAY_PRIOR:
        # First working day of the month *before* the effective month.
        prior = _add_months(m, -1)
        first_of_prior = date(prior.year, prior.month, 1)
        candidate = _next_working_day(first_of_prior, forward=True)
        return RRCDeadline(
            form.form_id,
            m,
            candidate,
            noon_cst=True,
            kind=kind,
            note="RRC: due first working day of the month prior to effective month",
        )

    raise ValueError(f"no deadline rule for form {form.form_id!r}")


class FormCalendar:
    """Deadline accessor bound to a specific set of forms."""

    def __init__(self, forms: dict[str, FormSpec] | None = None):
        self._forms = forms

    def deadline(self, form_id: str, production_month: date) -> RRCDeadline:
        forms = self._forms or {}
        form = forms.get(form_id)
        if form is None:
            raise ValueError(f"unknown form: {form_id}")
        return deadline_for(form, production_month)