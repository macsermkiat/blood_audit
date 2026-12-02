"""The individual doctor list (owner decision 2026-11-30, after a council review).

Each test pins one fairness property the list exists for: clean peers are
listed, a later unit issued on someone's older order stays out of their
rate, the unit's case mix sets the expected count, noise is never flagged,
the order follows excess events not raw rate, and clinician review is shown.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pytest

from bba.attribution import (
    DoctorRecord,
    EventVerdict,
    build_doctor_list,
    build_rankings,
    write_doctor_list_csv,
    write_rankings_html,
)
from bba.attribution.bucket_context import aggregate_department_bucket_context
from bba.attribution.doctor_list import DoctorListRow
from bba.attribution.doctor_list_outputs import render_doctor_list_table
from bba.attribution.page_text import DOCTOR_LIST_NOTES, Bilingual
from bba.attribution.lab_stats import GroupLabStats
from bba.attribution.models import UNATTRIBUTED_DOCTOR_ID

SICU, WARD = "6705201", "1508701"


def _events(spec: Sequence[tuple[str, str, str, str]]) -> tuple[EventVerdict, ...]:
    """(doctor, unit, verdict, linkage_rule) per event; one order per event."""
    return tuple(
        EventVerdict(
            audit_id=f"a{i}",
            reqno=f"R{i}",
            linked_reqno=f"R{i}",
            component="red_cell",
            verdict=verdict,
            requesting_unit=unit,
            linkage_rule=rule,
        )
        for i, (_, unit, verdict, rule) in enumerate(spec)
    )


def _doctors(spec: Sequence[tuple[str, str, str, str]]) -> dict[str, str]:
    """A blank doctor leaves the order without ``DCTREQ`` (unattributed)."""
    return {f"R{i}": doctor for i, (doctor, *_) in enumerate(spec) if doctor}


_REGISTRY = {
    "D1": DoctorRecord(
        dct="D1",
        display_name="<b>one</b>",
        deptlct="ANES",
        deptname="Anesthesia",
        role="resident",
    ),
    "D2": DoctorRecord(
        dct="D2",
        display_name="two",
        deptlct="SURG",
        deptname="Surgery",
        role="resident",
    ),
    "D3": DoctorRecord(
        dct="D3", display_name="three", deptlct="MED", deptname="Medicine", role="staff"
    ),
}


def _rows(spec, **kwargs):
    rows = build_doctor_list(_events(spec), _doctors(spec), _REGISTRY, **kwargs)
    return {r.doctor_id: r for r in rows}, [r.doctor_id for r in rows]


def test_doctors_with_no_inappropriate_event_are_listed() -> None:
    # The top-N ranking drops them; then the committee sees only the flagged
    # doctor and none of the clean peers on the same unit.
    spec = [("D1", SICU, "INAPPROPRIATE", "own"), ("D2", SICU, "APPROPRIATE", "own")]
    rows, _ = _rows(spec)
    assert set(rows) == {"D1", "D2"}
    assert rows["D2"].inappropriate == 0 and rows["D2"].scored == 1


def test_a_later_unit_on_an_older_order_is_counted_beside_the_rate_not_in_it() -> None:
    # Issued a day or two later, it may have been decided by whoever was on
    # duty; the orderer's rate must not carry it.
    spec = [
        ("D1", SICU, "APPROPRIATE", "own"),
        ("D1", SICU, "APPROPRIATE", "fresh_order"),
        ("D1", SICU, "INAPPROPRIATE", "standing_order"),
    ]
    row = _rows(spec)[0]["D1"]
    assert (row.scored, row.inappropriate, row.rate) == (2, 0, 0.0)
    assert (row.later_issued_scored, row.later_issued_inappropriate) == (1, 1)


def test_returned_and_peri_op_exempt_events_are_not_scored() -> None:
    spec = [
        ("D1", SICU, "RETURNED_NOT_TRANSFUSED", "own"),
        ("D1", SICU, "PERIOP_TRANSFUSION_EXEMPT", "own"),
        ("D1", SICU, "NEEDS_REVIEW", "own"),
    ]
    row = _rows(spec)[0]["D1"]
    assert (row.scored, row.inappropriate) == (1, 0)


def test_expected_comes_from_the_other_doctors_in_the_same_units() -> None:
    # SICU peers run at 50%; a SICU resident at that rate has no excess,
    # while a ward doctor at 50% where ward peers run at 25% does.
    spec = (
        [("D1", SICU, "INAPPROPRIATE", "own")] * 3
        + [("D1", SICU, "APPROPRIATE", "own")] * 3
        + [("D2", SICU, "INAPPROPRIATE", "own")] * 2
        + [("D2", SICU, "APPROPRIATE", "own")] * 2
        + [("D3", WARD, "INAPPROPRIATE", "own")] * 2
        + [("D3", WARD, "APPROPRIATE", "own")] * 2
        + [("D2", WARD, "INAPPROPRIATE", "own")]
        + [("D2", WARD, "APPROPRIATE", "own")] * 3
    )
    rows, _ = _rows(spec)
    assert rows["D1"].expected == pytest.approx(3.0)
    assert rows["D1"].excess == pytest.approx(0.0)
    assert rows["D3"].expected == pytest.approx(1.0)
    assert rows["D3"].excess == pytest.approx(1.0)


def test_a_doctor_who_places_most_of_a_units_orders_is_not_compared_with_themselves() -> (
    None
):
    # Counting their own events in the unit rate would set expected near
    # their own count and hide them among the clean doctors.
    spec = (
        [("D1", SICU, "INAPPROPRIATE", "own")] * 12
        + [("D1", SICU, "APPROPRIATE", "own")] * 6
        + [("D2", SICU, "APPROPRIATE", "own")] * 2
    )
    row = _rows(spec)[0]["D1"]
    assert row.expected == pytest.approx(0.0)
    assert row.above_expected is True


def test_a_unit_with_no_other_orderer_falls_back_to_the_other_doctors_rate() -> None:
    spec = (
        [("D1", "9999999", "INAPPROPRIATE", "own")] * 2
        + [("D1", "9999999", "APPROPRIATE", "own")] * 2
        + [("D2", WARD, "INAPPROPRIATE", "own")]
        + [("D2", WARD, "APPROPRIATE", "own")] * 3
    )
    row = _rows(spec)[0]["D1"]
    assert row.no_peer_events == 4
    assert row.expected == pytest.approx(1.0)  # 4 events at the others' 25%


def test_the_order_follows_excess_events_not_raw_rate() -> None:
    # D1 has the higher rate (4/6) but works where everyone runs high; D3
    # (4/8) orders far above a low-rate ward, so D3 heads the list.
    spec = (
        [("D1", SICU, "INAPPROPRIATE", "own")] * 4
        + [("D1", SICU, "APPROPRIATE", "own")] * 2
        + [("D2", SICU, "INAPPROPRIATE", "own")] * 4
        + [("D2", SICU, "APPROPRIATE", "own")] * 2
        + [("D3", WARD, "INAPPROPRIATE", "own")] * 4
        + [("D3", WARD, "APPROPRIATE", "own")] * 4
        + [("D2", WARD, "APPROPRIATE", "own")] * 12
    )
    rows, order = _rows(spec)
    assert rows["D1"].rate > rows["D3"].rate
    assert order[0] == "D3"


def test_a_tiny_sample_is_never_flagged_above_expected() -> None:
    # 1/1 has a Wilson low end near 0.21, above a 10% unit rate; with one
    # event that is noise, not a pattern.
    spec = [("D1", WARD, "INAPPROPRIATE", "own")] + [
        ("D2", WARD, "APPROPRIATE", "own")
    ] * 9
    row = _rows(spec)[0]["D1"]
    assert row.rate_ci_low is not None and row.rate_ci_low > 0.1
    assert row.above_expected is False


@pytest.mark.parametrize(("n", "flagged"), [(4, False), (5, True)])
def test_the_flag_needs_five_events_even_when_every_one_is_inappropriate(
    n: int, flagged: bool
) -> None:
    spec = [("D1", WARD, "INAPPROPRIATE", "own")] * n + [
        ("D2", WARD, "APPROPRIATE", "own")
    ] * 40
    assert _rows(spec)[0]["D1"].above_expected is flagged


def test_a_doctor_well_above_their_units_is_flagged() -> None:
    spec = [("D1", WARD, "INAPPROPRIATE", "own")] * 8 + [
        ("D2", WARD, "APPROPRIATE", "own")
    ] * 40
    rows, _ = _rows(spec)
    assert rows["D1"].above_expected is True
    assert rows["D2"].above_expected is False


def test_owner_review_counts_only_the_doctors_inappropriate_events() -> None:
    spec = [
        ("D1", SICU, "INAPPROPRIATE", "own"),  # a0: owner agrees
        ("D1", SICU, "INAPPROPRIATE", "own"),  # a1: owner disagrees
        ("D1", SICU, "INAPPROPRIATE", "own"),  # a2: not reviewed
        ("D1", SICU, "APPROPRIATE", "own"),  # a3: labelled, but not a finding
    ]
    labels = {"a0": "INAPPROPRIATE", "a1": "APPROPRIATE", "a3": "APPROPRIATE"}
    row = _rows(spec, owner_labels=labels)[0]["D1"]
    assert (row.owner_reviewed, row.owner_confirmed) == (2, 1)


def test_department_units_show_the_main_unit_and_the_rest() -> None:
    # "SICU 8 of 14" alone reads as if the other 6 do not exist.
    spec = [("D1", SICU, "INAPPROPRIATE", "own")] * 3 + [
        ("D1", WARD, "INAPPROPRIATE", "own"),
        ("D1", "9999999", "INAPPROPRIATE", "own"),
        ("D1", SICU, "APPROPRIATE", "own"),
    ]
    ctx = aggregate_department_bucket_context(
        _events(spec), _doctors(spec), _REGISTRY, "inappropriate"
    )["ANES"]
    assert (ctx.top_unit, ctx.top_unit_count) == (SICU, 3)
    assert (ctx.other_unit_events, ctx.other_unit_count) == (2, 2)
    assert (
        ctx.top_unit_count + ctx.other_unit_events
        == Counter(v for _, _, v, _ in spec)["INAPPROPRIATE"]
    )


def test_the_page_lists_doctors_unranked_with_the_reason_and_escaped_names(
    tmp_path: Path,
) -> None:
    spec = [("D1", SICU, "INAPPROPRIATE", "own")] * 3 + [
        ("D1", WARD, "INAPPROPRIATE", "own"),
        ("D2", SICU, "APPROPRIATE", "own"),
    ]
    events, doctors = _events(spec), _doctors(spec)
    result = build_rankings(
        verdicts=events, reqno_to_doctor=doctors, dct_registry=_REGISTRY
    )
    doctor_list = build_doctor_list(events, doctors, _REGISTRY)
    page = write_rankings_html(
        result,
        tmp_path / "p.html",
        verdict_source_label="test",
        unit_labels={SICU: "SICU"},
        doctor_list=doctor_list,
    ).read_text(encoding="utf-8")
    doctor_section = page.split(">Ordering doctors</span>")[1].split(">Top ")[0]
    assert ">Rank</span>" not in doctor_section
    assert "does not give rank numbers" in doctor_section
    assert "&lt;b&gt;one&lt;/b&gt;" in doctor_section and "<b>one</b>" not in page
    assert "6705201 SICU 3; 1 from 1 other unit" in page


def test_the_doctor_list_csv_has_one_row_per_doctor(tmp_path: Path) -> None:
    spec = [("D1", SICU, "INAPPROPRIATE", "own"), ("D2", SICU, "APPROPRIATE", "own")]
    rows = build_doctor_list(_events(spec), _doctors(spec), _REGISTRY)
    text = write_doctor_list_csv(rows, tmp_path / "d.csv").read_text(encoding="utf-8")
    header, *lines = text.splitlines()
    assert header.startswith(
        "doctor_id,doctor_name,role,department,scored,inappropriate,rate,"
    )
    assert len(lines) == 2


def test_the_list_reconciles_to_the_cohort_totals() -> None:
    # Every scored event lands on exactly one doctor, either in the rate or
    # in the later-issued count; nothing is dropped or double counted.
    spec = [
        ("D1", SICU, "INAPPROPRIATE", "own"),
        ("D1", SICU, "INAPPROPRIATE", "standing_order"),
        ("D2", WARD, "APPROPRIATE", "fresh_order"),
        ("D2", WARD, "NEEDS_REVIEW", "own"),
        ("D3", WARD, "PREOP_OVER_RESERVATION", "own"),
        ("D3", WARD, "RETURNED_NOT_TRANSFUSED", "own"),
    ]
    events, doctors = _events(spec), _doctors(spec)
    totals = build_rankings(
        verdicts=events, reqno_to_doctor=doctors, dct_registry=_REGISTRY
    ).totals
    rows = build_doctor_list(events, doctors, _REGISTRY)
    assert sum(r.scored + r.later_issued_scored for r in rows) == totals.total
    assert (
        sum(r.inappropriate + r.later_issued_inappropriate for r in rows)
        == totals.inappropriate
    )


@pytest.mark.parametrize(
    ("verdicts", "message"),
    [
        (("APPROPRIATE", "APPROPRIATE"), "more than once"),
        (("POTENTIALLY_INAPPROPRIATE",), "vocabulary"),
    ],
)
def test_bad_verdict_input_fails_loud(verdicts: tuple[str, ...], message: str) -> None:
    # A repeated event would count twice; an unfinished verdict would count
    # as a clean event.
    events = tuple(
        EventVerdict(
            audit_id="a0",
            reqno=f"R{i}",
            linked_reqno=f"R{i}",
            component="red_cell",
            verdict=v,
        )
        for i, v in enumerate(verdicts)
    )
    with pytest.raises(ValueError, match=message):
        build_doctor_list(events, {"R0": "D1", "R1": "D1"}, _REGISTRY)


def test_every_external_string_is_escaped(tmp_path: Path) -> None:
    registry = {
        "D1": DoctorRecord(
            dct="D1",
            display_name="n",
            deptlct="X",
            deptname="<i>dept</i>",
            role="<u>role</u>",
        )
    }
    spec = [("D1", SICU, "INAPPROPRIATE", "own")]
    events, doctors = _events(spec), _doctors(spec)
    page = write_rankings_html(
        build_rankings(verdicts=events, reqno_to_doctor=doctors, dct_registry=registry),
        tmp_path / "p.html",
        verdict_source_label="t",
        unit_labels={SICU: "<s>unit</s>"},
        doctor_list=build_doctor_list(events, doctors, registry),
    ).read_text(encoding="utf-8")
    for raw in ("<i>dept</i>", "<u>role</u>", "<s>unit</s>"):
        assert raw not in page


def test_the_page_note_does_not_call_the_doctor_list_ranked(tmp_path: Path) -> None:
    spec = [("D1", SICU, "INAPPROPRIATE", "own"), ("D2", SICU, "APPROPRIATE", "own")]
    events, doctors = _events(spec), _doctors(spec)
    page = write_rankings_html(
        build_rankings(
            verdicts=events, reqno_to_doctor=doctors, dct_registry=_REGISTRY
        ),
        tmp_path / "p.html",
        verdict_source_label="t",
        doctor_list=build_doctor_list(events, doctors, _REGISTRY),
    ).read_text(encoding="utf-8")
    assert "Tables are ranked" not in page
    assert "The department table is ranked" in page


def test_a_source_without_requesting_units_shows_no_unit_column(tmp_path: Path) -> None:
    # rank_doctors.py builds verdicts with no unit; every department would
    # otherwise read "unknown".
    events = tuple(
        EventVerdict(
            audit_id=f"a{i}",
            reqno=f"R{i}",
            linked_reqno=f"R{i}",
            component="red_cell",
            verdict="INAPPROPRIATE",
        )
        for i in range(2)
    )
    page = write_rankings_html(
        build_rankings(
            verdicts=events,
            reqno_to_doctor={"R0": "D1", "R1": "D1"},
            dct_registry=_REGISTRY,
        ),
        tmp_path / "p.html",
        verdict_source_label="t",
    ).read_text(encoding="utf-8")
    assert "Requesting units" not in page
    assert "unknown" not in page


def test_a_doctor_with_no_one_to_compare_with_is_never_flagged() -> None:
    # With no other doctor's events, a 0% "peer rate" is a missing number,
    # not a measurement; it would flag any doctor working alone.
    spec = [("D1", SICU, "INAPPROPRIATE", "own")] * 5
    row = _rows(spec)[0]["D1"]
    assert row.expected is None
    assert row.excess is None
    assert row.above_expected is False


def test_orders_with_no_doctor_are_not_anyones_peers_and_not_a_person() -> None:
    # Unattributed orders may be the doctor's own, so they cannot set the
    # doctor's benchmark; they stay in the list only to reconcile totals.
    spec = (
        [("D1", SICU, "INAPPROPRIATE", "own")] * 5
        + [("", SICU, "APPROPRIATE", "own")] * 2
        + [("D2", WARD, "INAPPROPRIATE", "own")]
        + [("D2", WARD, "APPROPRIATE", "own")] * 4
    )
    rows, order = _rows(spec)
    assert rows["D1"].no_peer_events == 5
    assert rows["D1"].expected == pytest.approx(1.0)  # 5 events at D2's 20%
    nobody = rows[UNATTRIBUTED_DOCTOR_ID]
    assert (nobody.scored, nobody.expected, nobody.above_expected) == (2, None, False)
    assert order[-1] == UNATTRIBUTED_DOCTOR_ID


def test_blank_unit_codes_are_not_treated_as_one_shared_unit() -> None:
    # Two doctors with no unit code are not known to share a unit.
    spec = (
        [("D1", "", "INAPPROPRIATE", "own")] * 5
        + [("D2", "", "APPROPRIATE", "own")] * 5
        + [("D3", WARD, "INAPPROPRIATE", "own")]
        + [("D3", WARD, "APPROPRIATE", "own")]
    )
    row = _rows(spec)[0]["D1"]
    assert row.no_peer_events == 5
    assert row.expected == pytest.approx(5 / 7)  # the other doctors' 1 of 7


def test_no_label_file_reads_differently_from_no_labelled_event() -> None:
    spec = [("D1", SICU, "INAPPROPRIATE", "own")]
    unlabelled = _rows(spec)[0]["D1"]
    labelled_elsewhere = _rows(spec, owner_labels={"zz": "APPROPRIATE"})[0]["D1"]
    assert (unlabelled.owner_reviewed, unlabelled.owner_confirmed) == (None, None)
    assert (labelled_elsewhere.owner_reviewed, labelled_elsewhere.owner_confirmed) == (
        0,
        0,
    )
    page = render_doctor_list_table((unlabelled, labelled_elsewhere), {})
    assert "labels not supplied" in page
    assert "none labelled" in page


def test_the_trigger_cell_shows_the_range_not_only_the_mean() -> None:
    # Two doctors with the same mean can differ widely in their lowest value.
    row = DoctorListRow(
        doctor_id="D1",
        doctor_name="one",
        role="",
        department="",
        scored=2,
        inappropriate=0,
        expected=0.0,
        above_expected=False,
        main_unit=SICU,
        main_unit_count=2,
        later_issued_scored=0,
        later_issued_inappropriate=0,
        lab=GroupLabStats(mean_hb=7.0, hb_order_n=2, hb_min=6.0, hb_max=8.0),
    )
    assert "Hb 7.0 g/dL (n=2; 6.0&ndash;8.0)" in render_doctor_list_table((row,), {})


def test_the_fallback_rate_is_named_as_this_audit_not_the_hospital(
    tmp_path: Path,
) -> None:
    # The run sees only the events in this report, often a sampled bundle.
    spec = [("D1", "9999999", "INAPPROPRIATE", "own")] + [
        ("D2", WARD, "APPROPRIATE", "own")
    ] * 2
    rows = build_doctor_list(_events(spec), _doctors(spec), _REGISTRY)
    cell_page = render_doctor_list_table(rows, {})
    assert "hospital" not in cell_page
    assert "other doctors in this audit" in cell_page
    notes_en = " ".join(note.en for note in DOCTOR_LIST_NOTES)
    assert "hospital rate" not in notes_en
    assert "all other doctors in this audit" in notes_en


def test_the_page_does_not_read_overlapping_ranges_as_no_difference(
    tmp_path: Path,
) -> None:
    # Overlapping 95% ranges do not test a difference (40/100 vs 55/100
    # overlap, yet differ at p = 0.03).
    spec = [("D1", SICU, "INAPPROPRIATE", "own"), ("D2", SICU, "APPROPRIATE", "own")]
    events, doctors = _events(spec), _doctors(spec)
    result = build_rankings(
        verdicts=events, reqno_to_doctor=doctors, dct_registry=_REGISTRY
    )
    page = write_rankings_html(
        result,
        tmp_path / "p.html",
        verdict_source_label="test",
        doctor_list=build_doctor_list(events, doctors, _REGISTRY),
    ).read_text(encoding="utf-8")
    assert "not a real difference" not in page
    assert "uncertainty" in page


def _two_doctor_page(tmp_path: Path, label: Bilingual | str) -> str:
    spec = [("D1", SICU, "INAPPROPRIATE", "own"), ("D2", SICU, "APPROPRIATE", "own")]
    events, doctors = _events(spec), _doctors(spec)
    result = build_rankings(
        verdicts=events, reqno_to_doctor=doctors, dct_registry=_REGISTRY
    )
    return write_rankings_html(
        result,
        tmp_path / "p.html",
        verdict_source_label=label,
        doctor_list=build_doctor_list(events, doctors, _REGISTRY),
    ).read_text(encoding="utf-8")


def test_every_sentence_on_the_page_has_an_english_and_a_thai_version(
    tmp_path: Path,
) -> None:
    # The language button hides one language; a sentence in one language only
    # would vanish for the reader of the other.
    page = _two_doctor_page(tmp_path, Bilingual("source", "ที่มา"))
    assert page.count('class="i18n" lang="en"') == page.count('class="i18n" lang="th"')
    assert page.count('class="i18n" lang="en"') > 20
    assert 'data-lang="en"' in page and 'data-lang="th"' in page
    assert "วิธีอ่านรายชื่อแพทย์" in page and "How to read the doctor list" in page
    assert "ที่มาของผลประเมิน: ที่มา" in page


def test_both_language_versions_of_the_label_are_escaped(tmp_path: Path) -> None:
    page = _two_doctor_page(tmp_path, Bilingual("<b>en</b>", "<b>ไทย</b>"))
    assert "<b>" not in page
    assert "&lt;b&gt;en&lt;/b&gt;" in page and "&lt;b&gt;ไทย&lt;/b&gt;" in page


def test_a_plain_label_shows_in_both_languages(tmp_path: Path) -> None:
    # rank_doctors.py still passes an English-only string.
    page = _two_doctor_page(tmp_path, "pilot label")
    assert page.count("pilot label") == 2
