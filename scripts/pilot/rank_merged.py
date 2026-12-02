"""Doctor / department ranking from the pilot's MERGED verdicts, per component.

``rank_doctors.py`` with ``BBA_VERDICT_SOURCE=pipeline`` reads the audit store,
which holds LLM-leg rows only: every order the deterministic leg finalised
(APPROPRIATE auto-clears, returns, exemptions) is missing, so the denominators
are wrong. This script merges ``report.csv`` (deterministic final verdicts)
with ``llm_report.json`` (LLM final verdicts, which replace the deterministic
NEEDS_REVIEW / POTENTIALLY_INAPPROPRIATE they were routed from) and ranks one
component at a time, so the mean / min / max trigger columns are Hb for RBC
and platelet count for platelets. Both files hold one record per issue event
(blood_audit #276); they join on ``audit_id`` and each event is credited to
the doctor of its ``linked_reqno``. It replaces the scratch glue used for the
2026-09-19 hematology ranking, which was never committed.

    BBA_PILOT_WORK_DIR=/tmp/bba_hemato python scripts/pilot/rank_merged.py red_cell
    BBA_PILOT_WORK_DIR=/tmp/bba_hemato python scripts/pilot/rank_merged.py platelet

Outputs ``<work>/<component>_doctor_list.csv`` (every ordering doctor,
unranked; see :mod:`bba.attribution.doctor_list`),
``<component>_department_ranking.csv`` and ``<component>_doctor_rankings.html``.

``BBA_UNIT_LABELS_CSV`` optionally names an owner-written CSV (columns
``unit,label``) that labels requesting-unit codes on the HTML page, e.g.
``6705201,SICU``; the export carries no location-name table.
``BBA_OWNER_LABELS_CSV`` optionally names the owner's per-event labels
(columns ``audit_id,owner_label``); the doctor list counts how many of each
doctor's inappropriate events the owner reviewed and confirmed.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from bba.attribution import (
    EventVerdict,
    build_doctor_list,
    build_rankings,
    load_dct_registry,
    load_order_labs,
    load_reqno_to_doctor,
    write_doctor_list_csv,
    write_ranking_csv,
    write_rankings_html,
)
from bba.attribution.models import LinkageRule
from bba.attribution.page_text import COMPONENT_TH, Bilingual

WORK = Path(os.environ.get("BBA_PILOT_WORK_DIR", "/tmp/bba_mini"))
_BLOODBANK = Path(__file__).resolve().parents[2].parent / "Bloodbank" / "data"
# The bundle's BDVST copy has no DCTREQ (ordering doctor); the full export does.
BDVST_CSV = Path(
    os.environ.get("BBA_BDVST_CSV", str(_BLOODBANK / "encrypted" / "BDVST.csv"))
)
DCT_CSV = Path(os.environ.get("BBA_DCT_CSV", str(_BLOODBANK / "raw" / "DCT.csv")))
UNIT_LABELS_CSV = os.environ.get("BBA_UNIT_LABELS_CSV", "")
OWNER_LABELS_CSV = os.environ.get("BBA_OWNER_LABELS_CSV", "")
COMPONENTS = ("red_cell", "platelet")
# Deterministic verdicts the LLM leg is dispatched from; every other verdict is
# a deterministic terminal.
ROUTED_TO_LLM = frozenset({"NEEDS_REVIEW", "POTENTIALLY_INAPPROPRIATE"})
INAPPROPRIATE = frozenset({"INAPPROPRIATE", "PREOP_OVER_RESERVATION"})
# Event-level columns the ranking needs beyond the verdict: the requesting
# unit (added in #289) and how the event found its credited order.
_EVENT_COLUMNS = ("linked_order_rfrlct", "linkage_rule")
OWNER_LABEL_VALUES = frozenset(
    {
        "APPROPRIATE",
        "INAPPROPRIATE",
        "PREOP_OVER_RESERVATION",
        "NEEDS_REVIEW",
        "INSUFFICIENT_EVIDENCE",
        "RETURNED_NOT_TRANSFUSED",
        "PERIOP_TRANSFUSION_EXEMPT",
    }
)


def _report_rows_by_audit_id(path: Path) -> dict[str, dict[str, str]]:
    """report.csv rows keyed by audit_id. A repeated audit_id would let one
    event's verdict overwrite another's, so it fails loud."""
    rows: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or ())
        if "audit_id" not in fields:
            raise ValueError(
                f"{path} has no audit_id column (a REQNO-level report from "
                "before issue events?); re-run run_pipeline.py"
            )
        missing = [c for c in _EVENT_COLUMNS if c not in fields]
        if missing:
            raise ValueError(
                f"{path} has no {missing} column(s) (a report from before "
                "#289); re-run run_pipeline.py"
            )
        for row in reader:
            audit_id = (row.get("audit_id") or "").strip()
            if not audit_id:
                raise ValueError(
                    f"{path} has a row without audit_id (a REQNO-level report "
                    "from before issue events?); re-run run_pipeline.py"
                )
            if audit_id in rows:
                raise ValueError(f"{path} holds audit_id {audit_id} twice")
            rows[audit_id] = row
    return rows


def load_unit_labels(path: Path) -> dict[str, str]:
    """Owner-written ``unit,label`` CSV; a unit listed twice fails loud."""
    labels: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not {"unit", "label"} <= set(reader.fieldnames or ()):
            raise ValueError(f"{path} needs columns unit,label")
        for row in reader:
            unit = (row["unit"] or "").strip()
            if not unit:
                raise ValueError(f"{path} has a row without a unit code")
            if unit in labels:
                raise ValueError(f"{path} lists unit {unit} twice")
            labels[unit] = row["label"].strip()
    return labels


def load_owner_labels(path: Path) -> dict[str, str]:
    """audit_id -> the owner's verdict. A repeated audit_id or an unknown
    label fails loud: a typo would silently count as unconfirmed."""
    labels: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not {"audit_id", "owner_label"} <= set(reader.fieldnames or ()):
            raise ValueError(f"{path} needs columns audit_id,owner_label")
        for line, row in enumerate(reader, start=2):
            audit_id = (row["audit_id"] or "").strip()
            label = (row["owner_label"] or "").strip()
            if not audit_id:
                raise ValueError(f"{path} line {line}: no audit_id")
            if label not in OWNER_LABEL_VALUES:
                raise ValueError(f"{path} line {line}: unknown owner_label {label!r}")
            if audit_id in labels:
                raise ValueError(f"{path} line {line}: audit_id labelled twice")
            labels[audit_id] = label
    return labels


def _llm_finals(path: Path) -> dict[str, str]:
    """The LLM leg's final verdict per audit_id (records without one skipped)."""
    finals: dict[str, str] = {}
    for rec in json.loads(path.read_text(encoding="utf-8")):
        if not rec.get("llm_final"):
            continue
        audit_id = rec["audit_id"]
        if audit_id in finals:
            raise ValueError(f"{path} holds audit_id {audit_id} twice")
        finals[audit_id] = rec["llm_final"]["final_classification"]
    return finals


def merged_verdicts(work: Path, component: str) -> tuple[EventVerdict, ...]:
    """Final verdict per issue event for one component: the LLM leg's where the
    deterministic leg routed the event to it, else the deterministic leg's.
    Excluded and no-issue REQNO-level rows are left out (listed, not scored).
    An LLM verdict for an event the report does not know is an error, never a
    silent drop."""
    det = _report_rows_by_audit_id(work / "report.csv")
    llm = _llm_finals(work / "llm_report.json")
    missing = sorted(set(llm) - set(det))
    if missing:
        raise ValueError(
            f"{work / 'llm_report.json'} holds LLM verdicts for events absent from "
            f"{work / 'report.csv'} (stale report?): {missing[:10]}"
        )
    out: list[EventVerdict] = []
    for audit_id, row in det.items():
        row_component = (row.get("component") or "red_cell").strip() or "red_cell"
        if row_component != component or row["classification"] == "excluded":
            continue
        # Only a verdict the deterministic leg ROUTED onward can be replaced by
        # the LLM leg's; a deterministic terminal (auto-clear, return, periop
        # exemption, MSBOS over-reservation) stands even if a stale LLM row
        # exists for the same event.
        replaceable = row["classification"] in ROUTED_TO_LLM
        model_decided = replaceable and audit_id in llm
        out.append(
            EventVerdict(
                audit_id=audit_id,
                reqno=row["reqno"],
                linked_reqno=row["linked_reqno"],
                component=row_component,
                verdict=llm[audit_id] if model_decided else row["classification"],
                model_decided=model_decided,
                requesting_unit=row["linked_order_rfrlct"].strip(),
                # pydantic rejects a value outside LinkageRule at construction.
                linkage_rule=cast(LinkageRule, row["linkage_rule"].strip()),
            )
        )
    return tuple(out)


def _model_decided_sentence(verdicts: tuple[EventVerdict, ...]) -> Bilingual:
    """How many inappropriate verdicts the LLM leg decided. It is true of
    every department alike, so it belongs on the page, not in a column."""
    flagged = [v for v in verdicts if v.verdict in INAPPROPRIATE]
    model = sum(v.model_decided for v in flagged)
    rules = len(flagged) - model
    return Bilingual(
        f"{model} of {len(flagged)} inappropriate verdicts are the LLM leg's "
        "judgement on events the rules could not settle; the other "
        f"{rules} were decided by the rules alone",
        f"ผลไม่เหมาะสมทั้งหมด {len(flagged)} รายการ มาจากโมเดล {model} รายการ"
        f"ในรายที่กฎตัดสินไม่ได้ อีก {rules} รายการกฎตัดสินเอง",
    )


def _owner_label_note(
    owner_labels: Mapping[str, str] | None, verdicts: tuple[EventVerdict, ...]
) -> Bilingual:
    """Whether owner labels were supplied and how many match. On the page,
    because a file keyed by the wrong id would otherwise read as a review
    that found nothing."""
    if owner_labels is None:
        return Bilingual(
            "owner labels: not supplied", "ส่วนไฟล์ label ของผู้ทบทวน รอบนี้ไม่ได้ใส่มา"
        )
    matched = len(set(owner_labels) & {v.audit_id for v in verdicts})
    return Bilingual(
        f"owner labels: {len(owner_labels)} in file, {matched} match these events",
        f"ส่วนไฟล์ label ของผู้ทบทวนมี {len(owner_labels)} รายการ "
        f"ตรงกับ event ในหน้านี้ {matched} รายการ",
    )


def _source_label(
    total: int,
    component: str,
    verdicts: tuple[EventVerdict, ...],
    owner_labels: Mapping[str, str] | None,
) -> Bilingual:
    model = _model_decided_sentence(verdicts)
    owner = _owner_label_note(owner_labels, verdicts)
    return Bilingual(
        f"{total} scored {component} issue events; deterministic verdicts with "
        "the LLM leg's final verdict where it ran; each event credited to the "
        f"doctor of its linked order; {model.en}; {owner.en}",
        f"event {COMPONENT_TH.get(component, component)}ที่ประเมินได้ {total} รายการ "
        "ผลประเมินมาจากกฎ ส่วนรายที่ส่งให้โมเดลใช้ผลสุดท้ายของโมเดล "
        f"{model.th} แต่ละ event นับให้แพทย์เจ้าของใบสั่งที่ผูกไว้ {owner.th}",
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in COMPONENTS:
        print(f"usage: rank_merged.py {{{'|'.join(COMPONENTS)}}}", file=sys.stderr)
        return 2
    component = args[0]
    for path, label in ((BDVST_CSV, "BDVST"), (DCT_CSV, "DCT registry")):
        if not path.exists():
            print(f"missing {label}: {path}", file=sys.stderr)
            return 1
    verdicts = merged_verdicts(WORK, component)
    if not verdicts:
        print(f"no {component} events in {WORK / 'report.csv'}", file=sys.stderr)
        return 1
    # Both optional label files are checked before the first write, so a
    # rejected file cannot leave new CSVs beside last run's page.
    unit_labels = load_unit_labels(Path(UNIT_LABELS_CSV)) if UNIT_LABELS_CSV else None
    owner_labels = (
        load_owner_labels(Path(OWNER_LABELS_CSV)) if OWNER_LABELS_CSV else None
    )
    reqno_to_doctor = load_reqno_to_doctor(BDVST_CSV)
    dct_registry = load_dct_registry(DCT_CSV)
    order_labs = load_order_labs(WORK / "report.csv")
    result = build_rankings(
        verdicts=verdicts,
        reqno_to_doctor=reqno_to_doctor,
        dct_registry=dct_registry,
        order_labs=order_labs,
    )
    doctor_list = build_doctor_list(
        verdicts,
        reqno_to_doctor,
        dct_registry,
        order_labs=order_labs,
        owner_labels=owner_labels,
    )
    doctor_csv = write_doctor_list_csv(
        doctor_list, WORK / f"{component}_doctor_list.csv"
    )
    dept_csv = write_ranking_csv(
        result.departments.rows, WORK / f"{component}_department_ranking.csv"
    )
    html = write_rankings_html(
        result,
        WORK / f"{component}_doctor_rankings.html",
        verdict_source_label=_source_label(
            result.totals.total, component, verdicts, owner_labels
        ),
        title=Bilingual(
            "Blood-order appropriateness: ordering doctors and departments",
            "ความเหมาะสมของการสั่งเลือด: แพทย์ผู้สั่งและแผนก",
        ),
        unit_labels=unit_labels,
        doctor_list=doctor_list,
    )
    t = result.totals
    print(
        f"{component}: {len(verdicts)} events from "
        f"{len({v.reqno for v in verdicts})} REQNOs; {t.total} scored "
        f"(appropriate {t.appropriate} / inappropriate {t.inappropriate} / "
        f"unresolved {t.unresolved}); returned {t.returned_not_transfused}, "
        f"periop exempt {t.periop_transfusion_exempt}"
    )
    if owner_labels is not None:
        matched = len(set(owner_labels) & {v.audit_id for v in verdicts})
        print(
            f"  owner labels: {len(owner_labels)} in file, {matched} match {component} events here"
        )
    print(f"  {doctor_csv}\n  {dept_csv}\n  {html}")
    stale = WORK / f"{component}_doctor_ranking.csv"
    if stale.exists():
        print(
            f"stale: {stale} was written by an older version of this script "
            f"and is not current; {doctor_csv.name} replaces it. Delete it.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
