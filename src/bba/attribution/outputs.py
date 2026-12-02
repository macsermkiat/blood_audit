"""Artifact writers for the ranking deliverable — CSV + standalone HTML.

CSV conventions are shared with :mod:`bba.report_generator.csv_writer`
(same ``\\n`` line endings, UTF-8 without BOM, same float rendering) so
the two report surfaces stay byte-consistent; the section-registry
writer itself is closed over a ``SectionName`` literal and is not
extended here.

The HTML artifact is deliberately standalone (inline CSS, no external
assets) so it can be shared with the transfusion committee as a single
file. Every dynamic string is escaped — doctor display names come from
an external export and are untrusted.
"""

from __future__ import annotations

import csv
import html
import io
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from bba.attribution.csv_support import format_cell as _format_cell
from bba.attribution.doctor_list import DoctorListRow
from bba.attribution.doctor_list_outputs import render_doctor_list_table
from bba.attribution.models import RankedRow, RankingResult, RankingTable
from bba.attribution.page_text import (
    DOCTOR_LIST_NOTES,
    DOCTOR_NOTES_HEADING,
    DOCTORS_HEADING,
    LANG_SCRIPT,
    LANG_STYLE,
    LANG_SWITCH,
    NO,
    NOTES_HEADING,
    UNKNOWN_UNIT,
    YES,
    Bilingual,
    bi,
    group_headers,
    notes_list,
    page_notes,
    plain,
    top_departments_heading,
    top_doctors_heading,
    totals_line,
    units_cell,
)
from bba.feature_flags import RETURNS_LEDGER_ENABLED
from bba.report_generator.csv_writer import CSV_ENCODING, CSV_NEWLINE


# A ranking CSV column: its header name paired with the accessor that
# reads the matching value off a row. The header row and every data row
# are both produced by walking this one ordered spec, so an appended
# column can never desync the header from the values (count or order).
_RankingColumn = tuple[str, Callable[[RankedRow], object]]

_LEADING_COLUMNS: tuple[_RankingColumn, ...] = (
    ("rank", lambda row: row.rank),
    ("group_id", lambda row: row.group_id),
    ("group_name", lambda row: row.group_name),
    ("total_orders", lambda row: row.total_orders),
    ("appropriate", lambda row: row.appropriate_count),
    ("inappropriate", lambda row: row.inappropriate_count),
    ("unresolved", lambda row: row.unresolved_count),
)
_RETURNS_COLUMNS: tuple[_RankingColumn, ...] = (
    ("returned_not_transfused", lambda row: row.returned_not_transfused_count),
    ("periop_transfusion_exempt", lambda row: row.periop_transfusion_exempt_count),
)
_TRAILING_COLUMNS: tuple[_RankingColumn, ...] = (
    ("bucket", lambda row: row.bucket),
    ("bucket_count", lambda row: row.bucket_count),
    ("bucket_rate", lambda row: row.bucket_rate),
    ("meets_min_orders", lambda row: row.meets_min_orders),
)
# Mean pre-transfusion triggers, appended after the thin-sample marker as
# raw mean + count per component (spec #131) — an empty cell when a mean is
# absent. Kept strictly separate: Hb from red-cell orders, platelet count
# from platelet orders.
_MEAN_COLUMNS: tuple[_RankingColumn, ...] = (
    # Each component's min / max sit beside its mean (clinician request
    # 2026-09-19: the range tells an outlier from a habit).
    ("mean_hb_g_dl", lambda row: row.mean_hb),
    ("hb_order_n", lambda row: row.hb_order_n),
    ("hb_min_g_dl", lambda row: row.hb_min),
    ("hb_max_g_dl", lambda row: row.hb_max),
    ("mean_platelet_k_ul", lambda row: row.mean_platelet),
    ("platelet_order_n", lambda row: row.platelet_order_n),
    ("platelet_min_k_ul", lambda row: row.platelet_min),
    ("platelet_max_k_ul", lambda row: row.platelet_max),
)
# How sure the rate is and where the events came from (owner review
# 2026-11-29): the Wilson 95% interval, then the requesting unit most bucket
# events came from and the rest (the unit columns are filled on department
# rows only).
# Appended last so earlier column positions stay put.
_CONTEXT_COLUMNS: tuple[_RankingColumn, ...] = (
    ("bucket_rate_ci_low", lambda row: row.bucket_rate_ci_low),
    ("bucket_rate_ci_high", lambda row: row.bucket_rate_ci_high),
    ("bucket_top_unit", lambda row: row.bucket_top_unit),
    ("bucket_top_unit_count", lambda row: row.bucket_top_unit_count),
    ("bucket_other_unit_events", lambda row: row.bucket_other_unit_events),
    ("bucket_other_unit_count", lambda row: row.bucket_other_unit_count),
)


def _ranking_columns() -> tuple[_RankingColumn, ...]:
    """The ordered CSV column spec. The returns-disposition columns are
    included only when the returns ledger is enabled; evaluated per call
    so a runtime flag flip (and the tests that monkeypatch it) is
    honoured, matching the prior helper's behaviour."""
    return (
        _LEADING_COLUMNS
        + (_RETURNS_COLUMNS if RETURNS_LEDGER_ENABLED else ())
        + _TRAILING_COLUMNS
        + _MEAN_COLUMNS
        + _CONTEXT_COLUMNS
    )


def _ranking_csv_columns() -> tuple[str, ...]:
    return tuple(name for name, _ in _ranking_columns())


RANKING_CSV_COLUMNS: tuple[str, ...] = _ranking_csv_columns()


def _row_cells(row: RankedRow) -> list[str]:
    return [_format_cell(accessor(row)) for _, accessor in _ranking_columns()]


def write_ranking_csv(rows: Sequence[RankedRow], path: Path) -> Path:
    """Write one ranking table to ``path`` and return it."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=CSV_NEWLINE)
    writer.writerow(_ranking_csv_columns())
    for row in rows:
        writer.writerow(_row_cells(row))
    path.write_text(buf.getvalue(), encoding=CSV_ENCODING, newline="")
    return path


_STYLE = """
body { font-family: system-ui, 'Sarabun', sans-serif; margin: 2rem auto;
       max-width: 64rem; color: #1a202c; }
h1 { font-size: 1.4rem; } h2 { font-size: 1.15rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
th, td { border: 1px solid #cbd5e0; padding: 0.35rem 0.6rem;
         text-align: left; }
th { background: #edf2f7; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
tr.below-threshold td { color: #718096; }
tr.flagged td { background: #fff5f5; }
p.caveat { background: #fffbea; border: 1px solid #ecc94b;
           padding: 0.6rem 0.9rem; font-size: 0.9rem; }
p.totals { font-size: 0.9rem; }
"""


def _format_mean(mean: float | None, n: int) -> str:
    """Render a trigger cell: ``mean (n=k)`` to one decimal when the group
    has a usable sample, otherwise an em-dash so absence of data is never
    mistaken for a low trigger."""
    if n > 0 and mean is not None:
        return f"{mean:.1f} (n={n})"
    return "&mdash;"


def _format_range(lo: float | None, hi: float | None, n: int) -> str:
    """Render a trigger range cell: ``lo–hi`` to one decimal when the group
    has a usable sample, otherwise an em-dash (same rule as the mean)."""
    if n > 0 and lo is not None and hi is not None:
        return f"{lo:.1f}&ndash;{hi:.1f}"
    return "&mdash;"


def _format_interval(lo: float | None, hi: float | None) -> str:
    if lo is None or hi is None:
        return "&mdash;"
    return f"{lo:.2f}&ndash;{hi:.2f}"


def _format_units(row: RankedRow, unit_labels: Mapping[str, str]) -> str:
    """``code label k; m from j other units``; the label only when the owner
    supplied one, and the remainder always shown."""
    if row.bucket_top_unit_count == 0:
        return "&mdash;"
    code = row.bucket_top_unit
    label = unit_labels.get(code, "")
    name: Bilingual | str = (
        html.escape(f"{code} {label}" if label else code) if code else UNKNOWN_UNIT
    )
    return bi(
        units_cell(
            name,
            row.bucket_top_unit_count,
            row.bucket_other_unit_events,
            row.bucket_other_unit_count,
        )
    )


def _render_table(
    table: RankingTable, unit_labels: Mapping[str, str], *, show_units: bool
) -> str:
    header_cells = "".join(
        f'<th class="num">{bi(text)}</th>' if numeric else f"<th>{bi(text)}</th>"
        for text, numeric in group_headers(
            html.escape(table.bucket),
            table.min_orders,
            returns=RETURNS_LEDGER_ENABLED,
            show_units=show_units,
        )
    )
    body_rows: list[str] = []
    for row in table.rows:
        css_class = "" if row.meets_min_orders else ' class="below-threshold"'
        threshold_mark = bi(YES if row.meets_min_orders else NO)
        returns_cell = (
            f'<td class="num">{row.returned_not_transfused_count}</td>'
            f'<td class="num">{row.periop_transfusion_exempt_count}</td>'
            if RETURNS_LEDGER_ENABLED
            else ""
        )
        units_cell = f"<td>{_format_units(row, unit_labels)}</td>" if show_units else ""
        body_rows.append(
            f"<tr{css_class}>"
            f'<td class="num">{row.rank}</td>'
            f"<td>{html.escape(row.group_id)}</td>"
            f"<td>{html.escape(row.group_name)}</td>"
            f'<td class="num">{row.total_orders}</td>'
            f'<td class="num">{row.appropriate_count}</td>'
            f'<td class="num">{row.inappropriate_count}</td>'
            f'<td class="num">{row.unresolved_count}</td>'
            f"{returns_cell}"
            f'<td class="num">{_format_cell(row.bucket_rate)}</td>'
            f'<td class="num">'
            f"{_format_interval(row.bucket_rate_ci_low, row.bucket_rate_ci_high)}</td>"
            f"{units_cell}"
            f"<td>{threshold_mark}</td>"
            f'<td class="num">{_format_mean(row.mean_hb, row.hb_order_n)}</td>'
            f'<td class="num">{_format_range(row.hb_min, row.hb_max, row.hb_order_n)}</td>'
            f'<td class="num">'
            f"{_format_mean(row.mean_platelet, row.platelet_order_n)}</td>"
            f'<td class="num">'
            f"{_format_range(row.platelet_min, row.platelet_max, row.platelet_order_n)}</td>"
            "</tr>"
        )
    return f"<table><thead><tr>{header_cells}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"


def _has_units(result: RankingResult) -> bool:
    """A verdict source without requesting units (rank_doctors.py) would
    render every department as "unknown"; drop the column instead."""
    return any(
        row.bucket_top_unit or row.bucket_other_unit_count
        for row in result.departments.rows
    )


def _escaped(text: Bilingual | str) -> Bilingual:
    if isinstance(text, str):
        return Bilingual(html.escape(text), html.escape(text))
    return Bilingual(html.escape(text.en), html.escape(text.th))


def write_rankings_html(
    result: RankingResult,
    path: Path,
    *,
    verdict_source_label: Bilingual | str,
    title: Bilingual | str = Bilingual(
        "Blood-order appropriateness: top ordering doctors and departments",
        "ความเหมาะสมของการสั่งเลือด: แพทย์ผู้สั่งและแผนกอันดับต้น",
    ),
    unit_labels: Mapping[str, str] | None = None,
    doctor_list: Sequence[DoctorListRow] | None = None,
) -> Path:
    """Write the doctor and department tables as one standalone HTML file.

    The page holds English and Thai (:mod:`bba.attribution.page_text`) with a
    button that switches between them. The notes state the verdict source,
    the ranked bucket, and the minimum-order threshold, so a small table
    cannot be over-read. A plain-string label or title shows unchanged in
    both languages. With ``doctor_list`` the doctor section is the full,
    unranked doctor list (owner decision 2026-11-30) instead of the top-N
    doctor table.
    """
    totals = result.totals
    labels = unit_labels or {}
    show_units = _has_units(result)
    notes = page_notes(
        source=_escaped(verdict_source_label),
        bucket=html.escape(result.doctors.bucket),
        min_orders=result.doctors.min_orders,
        has_doctor_list=doctor_list is not None,
        show_units=show_units,
    )
    totals_text = totals_line(
        total=totals.total,
        appropriate=totals.appropriate,
        inappropriate=totals.inappropriate,
        unresolved=totals.unresolved,
        returned=totals.returned_not_transfused if RETURNS_LEDGER_ENABLED else None,
        periop=totals.periop_transfusion_exempt if RETURNS_LEDGER_ENABLED else None,
    )
    doctor_section = (
        f"<h2>{bi(DOCTORS_HEADING)}</h2>\n"
        f"{notes_list(DOCTOR_NOTES_HEADING, DOCTOR_LIST_NOTES)}\n"
        f"{render_doctor_list_table(doctor_list, labels)}\n"
        if doctor_list is not None
        else f"<h2>{bi(top_doctors_heading(result.doctors.n))}</h2>\n"
        f"{_render_table(result.doctors, labels, show_units=False)}\n"
    )
    heading = _escaped(title)
    document = (
        "<!DOCTYPE html>\n"
        '<html lang="en" data-lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{plain(heading)}</title>\n"
        f"<style>{_STYLE}{LANG_STYLE}</style>\n</head>\n<body>\n"
        f"{LANG_SWITCH}\n"
        f"<h1>{bi(heading)}</h1>\n"
        f"{notes_list(NOTES_HEADING, notes)}\n"
        f'<p class="totals">{bi(totals_text)}</p>\n'
        f"{doctor_section}"
        f"<h2>{bi(top_departments_heading(result.departments.n))}</h2>\n"
        f"{_render_table(result.departments, labels, show_units=show_units)}\n"
        f"{LANG_SCRIPT}\n"
        "</body>\n</html>\n"
    )
    path.write_text(document, encoding="utf-8")
    return path
