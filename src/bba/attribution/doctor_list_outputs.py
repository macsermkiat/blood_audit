"""CSV and HTML table for the doctor list (:mod:`bba.attribution.doctor_list`).

Same CSV conventions as :mod:`bba.attribution.outputs`; every dynamic string
in the HTML is escaped (names come from an external export).
"""

from __future__ import annotations

import csv
import html
import io
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from bba.attribution.csv_support import format_cell
from bba.attribution.doctor_list import MIN_EVENTS_TO_FLAG, DoctorListRow
from bba.report_generator.csv_writer import CSV_ENCODING, CSV_NEWLINE

_Column = tuple[str, Callable[[DoctorListRow], object]]

DOCTOR_LIST_COLUMNS: tuple[_Column, ...] = (
    ("doctor_id", lambda r: r.doctor_id),
    ("doctor_name", lambda r: r.doctor_name),
    ("role", lambda r: r.role),
    ("department", lambda r: r.department),
    ("scored", lambda r: r.scored),
    ("inappropriate", lambda r: r.inappropriate),
    ("rate", lambda r: r.rate),
    ("rate_ci_low", lambda r: r.rate_ci_low),
    ("rate_ci_high", lambda r: r.rate_ci_high),
    ("expected", lambda r: r.expected),
    ("no_peer_events", lambda r: r.no_peer_events),
    ("excess", lambda r: r.excess),
    ("above_expected", lambda r: r.above_expected),
    ("main_unit", lambda r: r.main_unit),
    ("main_unit_count", lambda r: r.main_unit_count),
    ("later_issued_scored", lambda r: r.later_issued_scored),
    ("later_issued_inappropriate", lambda r: r.later_issued_inappropriate),
    ("owner_reviewed", lambda r: r.owner_reviewed),
    ("owner_confirmed", lambda r: r.owner_confirmed),
    ("mean_hb_g_dl", lambda r: r.lab.mean_hb),
    ("hb_order_n", lambda r: r.lab.hb_order_n),
    ("hb_min_g_dl", lambda r: r.lab.hb_min),
    ("hb_max_g_dl", lambda r: r.lab.hb_max),
    ("mean_platelet_k_ul", lambda r: r.lab.mean_platelet),
    ("platelet_order_n", lambda r: r.lab.platelet_order_n),
    ("platelet_min_k_ul", lambda r: r.lab.platelet_min),
    ("platelet_max_k_ul", lambda r: r.lab.platelet_max),
)


def write_doctor_list_csv(rows: Sequence[DoctorListRow], path: Path) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=CSV_NEWLINE)
    writer.writerow(name for name, _ in DOCTOR_LIST_COLUMNS)
    for row in rows:
        writer.writerow(format_cell(get(row)) for _, get in DOCTOR_LIST_COLUMNS)
    path.write_text(buf.getvalue(), encoding=CSV_ENCODING, newline="")
    return path


DOCTOR_LIST_CAVEAT = (
    "Ordering doctors: every doctor credited with a scored event, sorted by "
    "excess inappropriate events (inappropriate minus expected), not ranked. "
    "A doctor is the person who entered the linked order (BDVST.DCTREQ); a "
    "supervising doctor's decision is not in the data. Events, Inappropriate "
    "and the rate count only orders the doctor placed (their own order, or a "
    "new order placed between two issues). A later unit issued against the "
    "doctor's older order is listed separately and kept out of the rate, "
    "because whoever was on duty at issue may have decided it; the "
    "department table still counts those events. Expected is how many "
    "inappropriate events the doctor would have at the rate of the other "
    "doctors ordering from the same requesting units; the doctor is left out "
    "of their own comparison. Where the unit is unknown or no other doctor "
    "ordered from it, the rate of all other doctors in this audit is used "
    "(only the events in this report, not the whole hospital), and the "
    "Expected cell says for how many events. Orders with no recorded doctor "
    "are listed for the totals but are nobody's peers, since they may be the "
    "doctor's own; where there is no one to compare with, Expected and "
    f"Excess are empty. 'Above expected' is marked only with at least "
    f"{MIN_EVENTS_TO_FLAG} events and when the low end of the 95% range is "
    "above that expected rate. The 95% range treats events as independent; "
    "several events from one patient are linked, so the true range is wider. "
    "Owner-confirmed: of the doctor's inappropriate events a clinician has "
    "labelled, how many the clinician also judged inappropriate; labels on "
    "other events are not counted here. 'Labels not supplied' means the run "
    "had no owner label file; 'none labelled' means the file has no label "
    "for any of this doctor's inappropriate events."
)


def _unit_name(code: str, unit_labels: Mapping[str, str]) -> str:
    label = unit_labels.get(code, "")
    name = code or "unknown"
    return f"{name} {label}" if label else name


def _rate_cell(row: DoctorListRow) -> str:
    if row.rate is None or row.rate_ci_low is None or row.rate_ci_high is None:
        return "&mdash;"
    return f"{row.rate:.2f} ({row.rate_ci_low:.2f}&ndash;{row.rate_ci_high:.2f})"


def _trigger_cell(row: DoctorListRow) -> str:
    lab = row.lab
    if lab.hb_order_n and lab.mean_hb is not None:
        return (
            f"Hb {lab.mean_hb:.1f} g/dL (n={lab.hb_order_n}; "
            f"{lab.hb_min:.1f}&ndash;{lab.hb_max:.1f})"
        )
    if lab.platelet_order_n and lab.mean_platelet is not None:
        return (
            f"Plt {lab.mean_platelet:.0f} &times;10&sup3;/&micro;L "
            f"(n={lab.platelet_order_n}; "
            f"{lab.platelet_min:.0f}&ndash;{lab.platelet_max:.0f})"
        )
    return "&mdash;"


def _expected_cell(row: DoctorListRow) -> str:
    if row.expected is None:
        return "&mdash; (no other doctor to compare with)"
    if row.no_peer_events == 0:
        return f"{row.expected:.1f}"
    return (
        f"{row.expected:.1f} ({row.no_peer_events} vs other doctors in this audit: "
        "unit unknown or no other doctor in it)"
    )


def _excess_cell(row: DoctorListRow) -> str:
    return "&mdash;" if row.excess is None else f"{row.excess:+.1f}"


def _owner_cell(row: DoctorListRow) -> str:
    if row.owner_reviewed is None:
        return "labels not supplied"
    if row.owner_reviewed == 0:
        return "none labelled"
    return f"{row.owner_confirmed} of {row.owner_reviewed}"


def render_doctor_list_table(
    rows: Sequence[DoctorListRow], unit_labels: Mapping[str, str]
) -> str:
    header = (
        "<th>Code</th><th>Name</th><th>Role</th><th>Department</th>"
        "<th>Main unit (events)</th>"
        '<th class="num">Events</th><th class="num">Inappropriate</th>'
        '<th class="num">Rate (95% range)</th><th class="num">Expected</th>'
        '<th class="num">Excess</th><th>Above expected</th>'
        '<th class="num">Later units on their order (inappropriate of scored)</th>'
        "<th>Owner-confirmed</th><th>Mean pre-transfusion value (n; range)</th>"
    )
    body = []
    for row in rows:
        css = ' class="flagged"' if row.above_expected else ""
        unit = (
            f"{html.escape(_unit_name(row.main_unit, unit_labels))} "
            f"({row.main_unit_count} of {row.scored})"
            if row.scored
            else "&mdash;"
        )
        body.append(
            f"<tr{css}>"
            f"<td>{html.escape(row.doctor_id)}</td>"
            f"<td>{html.escape(row.doctor_name)}</td>"
            f"<td>{html.escape(row.role)}</td>"
            f"<td>{html.escape(row.department)}</td>"
            f"<td>{unit}</td>"
            f'<td class="num">{row.scored}</td>'
            f'<td class="num">{row.inappropriate}</td>'
            f'<td class="num">{_rate_cell(row)}</td>'
            f'<td class="num">{_expected_cell(row)}</td>'
            f'<td class="num">{_excess_cell(row)}</td>'
            f"<td>{'yes' if row.above_expected else 'no'}</td>"
            f'<td class="num">{row.later_issued_inappropriate} of {row.later_issued_scored}</td>'
            f"<td>{_owner_cell(row)}</td>"
            f"<td>{_trigger_cell(row)}</td>"
            "</tr>"
        )
    return (
        f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )
