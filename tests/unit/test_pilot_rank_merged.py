"""Merged verdicts for the ranking (scripts/pilot/rank_merged.py).

The audit store holds LLM-leg rows only, so a ranking read from it counts no
deterministic clear, return or exemption and its denominators are wrong. The
merge takes the deterministic verdict for every scored order and lets the LLM
leg's final verdict replace it where that leg ran. Records are per issue
event: they join on audit_id, never on REQNO, because one REQNO can hold
events with different verdicts and different linked orders (blood_audit #276).
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "pilot" / "rank_merged.py"


@pytest.fixture(scope="module")
def rank() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pilot_rank_merged", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_REPORT_HEADER = (
    "audit_id,reqno,linked_reqno,event_seq,classification,component,"
    "linked_order_rfrlct,linkage_rule\n"
)


def _work(tmp_path: Path) -> Path:
    (tmp_path / "report.csv").write_text(
        _REPORT_HEADER
        + "a1,R1,R1,1,APPROPRIATE,red_cell,6705201,own\n"  # deterministic clear, no LLM row
        "a2,R2,R2,1,NEEDS_REVIEW,red_cell, 1508701 ,standing_order\n"  # routed to the LLM
        "a3,R3,R3,1,NEEDS_REVIEW,platelet,6705201,own\n"  # routed to the LLM
        "p4,R4,,,excluded,,,\n"  # REQNO-level row: listed, not scored
        "a5,R5,R5,1,RETURNED_NOT_TRANSFUSED,platelet,6705201,own\n"
        "a6,R6,R6,1,PERIOP_TRANSFUSION_EXEMPT,red_cell,,own\n",
        encoding="utf-8",
    )
    (tmp_path / "llm_report.json").write_text(
        json.dumps(
            [
                {
                    "audit_id": "a2",
                    "reqno": "R2",
                    "llm_final": {"final_classification": "INAPPROPRIATE"},
                },
                {
                    "audit_id": "a3",
                    "reqno": "R3",
                    "llm_final": {"final_classification": "APPROPRIATE"},
                },
                # A stale LLM row for an event the deterministic leg finalised
                # (Codex on the PR): the terminal wins, the row is ignored.
                {
                    "audit_id": "a5",
                    "reqno": "R5",
                    "llm_final": {"final_classification": "INAPPROPRIATE"},
                },
                {
                    "audit_id": "a6",
                    "reqno": "R6",
                    "llm_final": {"final_classification": "INAPPROPRIATE"},
                },
                {"audit_id": "a9", "reqno": "R9", "llm_final": None},
            ]
        ),
        encoding="utf-8",
    )
    return tmp_path


def _by_id(records: tuple) -> dict[str, str]:
    return {r.audit_id: r.verdict for r in records}


def test_llm_final_replaces_the_deterministic_routing_verdict(
    rank: ModuleType, tmp_path: Path
) -> None:
    assert _by_id(rank.merged_verdicts(_work(tmp_path), "red_cell")) == {
        "a1": "APPROPRIATE",
        "a2": "INAPPROPRIATE",
        "a6": "PERIOP_TRANSFUSION_EXEMPT",
    }


def test_deterministic_terminals_stay_and_excluded_rows_drop(
    rank: ModuleType, tmp_path: Path
) -> None:
    assert _by_id(rank.merged_verdicts(_work(tmp_path), "platelet")) == {
        "a3": "APPROPRIATE",
        "a5": "RETURNED_NOT_TRANSFUSED",
    }


def test_components_never_mix(rank: ModuleType, tmp_path: Path) -> None:
    # The trigger columns are Hb for one and platelet count for the other, so
    # a mixed table would average unlike numbers.
    work = _work(tmp_path)
    assert not set(_by_id(rank.merged_verdicts(work, "red_cell"))) & set(
        _by_id(rank.merged_verdicts(work, "platelet"))
    )


def test_an_llm_verdict_for_an_event_missing_from_the_report_fails_loud(
    rank: ModuleType, tmp_path: Path
) -> None:
    # Codex on the PR: iterating the deterministic keys would silently drop an
    # LLM-judged event that a stale report.csv omits, and the ranking would
    # look complete.
    work = _work(tmp_path)
    (work / "llm_report.json").write_text(
        json.dumps(
            [
                {
                    "audit_id": "a99",
                    "reqno": "R99",
                    "llm_final": {"final_classification": "INAPPROPRIATE"},
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="a99"):
        rank.merged_verdicts(work, "red_cell")


def _case_21_work(tmp_path: Path) -> Path:
    """Four events of one REQNO: event 1 returned under its own order, events
    2-4 caused by fresh orders. Only event 3 went to the LLM."""
    (tmp_path / "report.csv").write_text(
        _REPORT_HEADER + "e1,R21,R21,1,RETURNED_NOT_TRANSFUSED,red_cell,6705201,own\n"
        "e2,R21,F2,2,NEEDS_REVIEW,red_cell,6705201,fresh_order\n"
        "e3,R21,F3,3,NEEDS_REVIEW,red_cell,6705201,fresh_order\n"
        "e4,R21,F4,4,PERIOP_TRANSFUSION_EXEMPT,red_cell,6705201,fresh_order\n",
        encoding="utf-8",
    )
    (tmp_path / "llm_report.json").write_text(
        json.dumps(
            [
                {
                    "audit_id": "e3",
                    "reqno": "R21",
                    "llm_final": {"final_classification": "APPROPRIATE"},
                }
            ]
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_every_event_of_a_reqno_is_kept_with_its_own_verdict_and_link(
    rank: ModuleType, tmp_path: Path
) -> None:
    # Before #276 the merge keyed on REQNO and silently kept the last event.
    records = rank.merged_verdicts(_case_21_work(tmp_path), "red_cell")

    assert [(r.audit_id, r.linked_reqno, r.verdict) for r in records] == [
        ("e1", "R21", "RETURNED_NOT_TRANSFUSED"),
        ("e2", "F2", "NEEDS_REVIEW"),
        ("e3", "F3", "APPROPRIATE"),
        ("e4", "F4", "PERIOP_TRANSFUSION_EXEMPT"),
    ]


def test_a_repeated_audit_id_in_the_report_fails_loud(
    rank: ModuleType, tmp_path: Path
) -> None:
    work = _case_21_work(tmp_path)
    with (work / "report.csv").open("a", encoding="utf-8") as fh:
        fh.write("e2,R21,F2,2,APPROPRIATE,red_cell,6705201,fresh_order\n")

    with pytest.raises(ValueError, match="e2"):
        rank.merged_verdicts(work, "red_cell")


def test_a_reqno_level_report_without_audit_ids_fails_loud(
    rank: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "report.csv").write_text(
        "reqno,classification,component\nR1,APPROPRIATE,red_cell\n",
        encoding="utf-8",
    )
    (tmp_path / "llm_report.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="audit_id"):
        rank.merged_verdicts(tmp_path, "red_cell")


def test_each_event_carries_who_decided_it_where_from_and_how_it_was_linked(
    rank: ModuleType, tmp_path: Path
) -> None:
    # The page states how many inappropriate verdicts were model judgements,
    # the department table names the requesting unit, and the doctor list
    # keeps standing-order events out of the orderer's rate. A stale LLM row
    # on a deterministic terminal (a6) must not count as a model decision.
    records = {r.audit_id: r for r in rank.merged_verdicts(_work(tmp_path), "red_cell")}

    assert {a: r.model_decided for a, r in records.items()} == {
        "a1": False,
        "a2": True,
        "a6": False,
    }
    assert records["a2"].requesting_unit == "1508701"
    assert records["a6"].requesting_unit == ""
    assert records["a2"].linkage_rule == "standing_order"
    assert records["a1"].linkage_rule == "own"


@pytest.mark.parametrize("column", ["linked_order_rfrlct", "linkage_rule"])
def test_a_report_without_an_event_column_fails_loud(
    rank: ModuleType, tmp_path: Path, column: str
) -> None:
    # A report from before #289 would show every unit as unknown and every
    # event as the orderer's own; the ranking must refuse it, not guess.
    header = _REPORT_HEADER.replace(f",{column}", "")
    (tmp_path / "report.csv").write_text(
        header + "a1,R1,R1,1,APPROPRIATE,red_cell,x\n", encoding="utf-8"
    )
    (tmp_path / "llm_report.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match=column):
        rank.merged_verdicts(tmp_path, "red_cell")


def test_owner_labels_load_by_audit_id(rank: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_text(
        "reqno,event_seq,audit_id,owner_label,owner_reason\n"
        "R1,1,a1,INAPPROPRIATE,x\nR2,1,a2,APPROPRIATE,y\n",
        encoding="utf-8",
    )
    assert rank.load_owner_labels(path) == {"a1": "INAPPROPRIATE", "a2": "APPROPRIATE"}


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (
            "a1,INAPROPRIATE\n",
            "unknown owner_label",
        ),  # a typo would count as unconfirmed
        ("a1,INAPPROPRIATE\na1,APPROPRIATE\n", "labelled twice"),
    ],
)
def test_owner_labels_fail_loud_on_a_typo_or_a_repeat(
    rank: ModuleType, tmp_path: Path, rows: str, message: str
) -> None:
    path = tmp_path / "labels.csv"
    path.write_text("audit_id,owner_label\n" + rows, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        rank.load_owner_labels(path)


def test_unit_labels_fail_loud_on_a_unit_listed_twice(
    rank: ModuleType, tmp_path: Path
) -> None:
    path = tmp_path / "units.csv"
    path.write_text("unit,label\n6705201,SICU\n6705201,MICU\n", encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        rank.load_unit_labels(path)
    path.write_text("unit,label\n6705201,SICU\n", encoding="utf-8")
    assert rank.load_unit_labels(path) == {"6705201": "SICU"}


def _production_inputs(
    rank: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    units_text: str = "unit,label\n6705201,SICU\n",
    owner_text: str | None = "audit_id,owner_label\na2,INAPPROPRIATE\nzz,APPROPRIATE\n",
) -> None:
    """A work dir with three red-cell events from two doctors, one LLM verdict."""
    lab_cols = ",hb_value_g_dl,hb_freshness,platelet_count_k_ul,platelet_freshness"
    (tmp_path / "report.csv").write_text(
        _REPORT_HEADER.rstrip("\n") + lab_cols + "\n"
        "a1,R1,R1,1,APPROPRIATE,red_cell,6705201,own,,missing,,missing\n"
        "a2,R2,R2,1,NEEDS_REVIEW,red_cell,6705201,own,,missing,,missing\n"
        "a3,R3,R3,1,PREOP_OVER_RESERVATION,red_cell,1508701,own,,missing,,missing\n",
        encoding="utf-8",
    )
    (tmp_path / "llm_report.json").write_text(
        json.dumps(
            [
                {
                    "audit_id": "a2",
                    "reqno": "R2",
                    "llm_final": {"final_classification": "INAPPROPRIATE"},
                }
            ]
        ),
        encoding="utf-8",
    )
    bdvst = tmp_path / "BDVST.csv"
    bdvst.write_text("REQNO,DCTREQ\nR1,D1\nR2,D1\nR3,D2\n", encoding="utf-8")
    dct = tmp_path / "DCT.csv"
    dct.write_text(
        "Dct,Prefix,Fname,Lname,Deptlct,Deptname,Dcttypename\n"
        "D1,,a,b,ANES,Anesthesia,resident\nD2,,c,d,SURG,Surgery,staff\n",
        encoding="utf-8",
    )
    units = tmp_path / "units.csv"
    units.write_text(units_text, encoding="utf-8")
    owner = ""
    if owner_text is not None:
        owner_path = tmp_path / "owner.csv"
        owner_path.write_text(owner_text, encoding="utf-8")
        owner = str(owner_path)
    for name, value in (
        ("WORK", tmp_path),
        ("BDVST_CSV", bdvst),
        ("DCT_CSV", dct),
        ("UNIT_LABELS_CSV", str(units)),
        ("OWNER_LABELS_CSV", owner),
    ):
        monkeypatch.setattr(rank, name, value)


def _doctor_rows(tmp_path: Path) -> dict[str, dict[str, str]]:
    text = (tmp_path / "red_cell_doctor_list.csv").read_text(encoding="utf-8")
    return {r["doctor_id"]: r for r in csv.DictReader(io.StringIO(text))}


def test_main_writes_the_doctor_list_page_with_labels_and_the_model_sentence(
    rank: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    # The production run: the list CSV replaces the top-N doctor CSV, the
    # owner's unit and verdict labels reach the page, and the page states
    # how many inappropriate verdicts were model judgements.
    _production_inputs(rank, tmp_path, monkeypatch)

    assert rank.main(["red_cell"]) == 0

    rows = _doctor_rows(tmp_path)
    assert set(rows) == {"D1", "D2"}
    assert not (tmp_path / "red_cell_doctor_ranking.csv").exists()
    page = (tmp_path / "red_cell_doctor_rankings.html").read_text(encoding="utf-8")
    assert "1 of 2 inappropriate verdicts are the LLM leg" in page
    assert "6705201 SICU" in page
    assert (rows["D1"]["owner_reviewed"], rows["D1"]["owner_confirmed"]) == ("1", "1")
    assert rows["D1"]["role"] == "resident"
    assert (
        "owner labels: 2 in file, 1 match red_cell events here"
        in capsys.readouterr().out
    )


def test_the_page_says_when_owner_labels_were_supplied_and_how_many_matched(
    rank: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The page is read without the terminal. A label file keyed by the wrong
    # id must not look like a review that found nothing.
    _production_inputs(
        rank, tmp_path, monkeypatch, owner_text="audit_id,owner_label\nzz,APPROPRIATE\n"
    )
    assert rank.main(["red_cell"]) == 0
    page = (tmp_path / "red_cell_doctor_rankings.html").read_text(encoding="utf-8")
    assert "owner labels: 1 in file, 0 match these events" in page


def test_without_an_owner_label_file_the_review_columns_are_blank_not_zero(
    rank: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Zero would say no event was confirmed; blank says no labels were given.
    _production_inputs(rank, tmp_path, monkeypatch, owner_text=None)
    assert rank.main(["red_cell"]) == 0
    row = _doctor_rows(tmp_path)["D1"]
    assert (row["owner_reviewed"], row["owner_confirmed"]) == ("", "")
    page = (tmp_path / "red_cell_doctor_rankings.html").read_text(encoding="utf-8")
    assert "owner labels: not supplied" in page
    assert "labels not supplied" in page


def test_a_bad_unit_label_file_fails_before_any_output_is_written(
    rank: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Failing after the CSVs are written leaves new CSVs beside last run's page.
    _production_inputs(
        rank,
        tmp_path,
        monkeypatch,
        units_text="unit,label\n6705201,SICU\n6705201,MICU\n",
    )
    with pytest.raises(ValueError, match="twice"):
        rank.main(["red_cell"])
    assert not list(tmp_path.glob("red_cell_*"))


def test_a_doctor_ranking_csv_left_by_an_older_run_is_called_out(
    rank: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    # The script no longer writes it, so an old copy would sit beside the new
    # outputs looking current.
    _production_inputs(rank, tmp_path, monkeypatch)
    stale = tmp_path / "red_cell_doctor_ranking.csv"
    stale.write_text("old\n", encoding="utf-8")
    assert rank.main(["red_cell"]) == 0
    err = capsys.readouterr().err
    assert str(stale) in err
    assert "older version" in err
