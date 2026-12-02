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
from bba.attribution.doctor_list import DoctorListRow
from bba.attribution.page_text import (
    DOCTOR_LIST_HEADERS,
    LABELS_NOT_SUPPLIED,
    NO,
    NO_COMPARISON,
    NONE_LABELLED,
    UNKNOWN_UNIT,
    YES,
    Bilingual,
    bi,
    expected_with_fallback,
    of,
)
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


def _unit_name(code: str, unit_labels: Mapping[str, str]) -> str:
    """Escaped unit code plus the owner's label, when one was supplied."""
    if not code:
        return bi(UNKNOWN_UNIT)
    label = unit_labels.get(code, "")
    return html.escape(f"{code} {label}" if label else code)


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
        return bi(NO_COMPARISON)
    if row.no_peer_events == 0:
        return f"{row.expected:.1f}"
    return bi(expected_with_fallback(f"{row.expected:.1f}", row.no_peer_events))


def _excess_cell(row: DoctorListRow) -> str:
    return "&mdash;" if row.excess is None else f"{row.excess:+.1f}"


def _owner_cell(row: DoctorListRow) -> str:
    if row.owner_reviewed is None or row.owner_confirmed is None:
        return bi(LABELS_NOT_SUPPLIED)
    if row.owner_reviewed == 0:
        return bi(NONE_LABELLED)
    return bi(of(row.owner_confirmed, row.owner_reviewed))


def _header(cells: tuple[tuple[Bilingual, bool], ...]) -> str:
    return "".join(
        f'<th class="num">{bi(text)}</th>' if numeric else f"<th>{bi(text)}</th>"
        for text, numeric in cells
    )


def render_doctor_list_table(
    rows: Sequence[DoctorListRow], unit_labels: Mapping[str, str]
) -> str:
    header = _header(DOCTOR_LIST_HEADERS)
    body = []
    for row in rows:
        css = ' class="flagged"' if row.above_expected else ""
        unit = (
            f"{_unit_name(row.main_unit, unit_labels)} "
            f"({bi(of(row.main_unit_count, row.scored))})"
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
            f"<td>{bi(YES if row.above_expected else NO)}</td>"
            f'<td class="num">'
            f"{bi(of(row.later_issued_inappropriate, row.later_issued_scored))}</td>"
            f"<td>{_owner_cell(row)}</td>"
            f"<td>{_trigger_cell(row)}</td>"
            "</tr>"
        )
    return (
        f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )
