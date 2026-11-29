"""Guard the pilot report schema so a flag-off run stays byte-identical.

The returns-ledger columns are appended to ``REPORT_FIELDNAMES`` only when
``RETURNS_LEDGER_ENABLED`` is on. This test freezes the base schema (so an
accidental edit that would change today's report.csv header fails loudly) and
pins the exact returns columns.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

# The exact report.csv base schema (flag OFF), one row per issue event since
# blood_audit #276 (plan 4.2: event identity, linkage and cutoff columns; the
# PICK-based dispense_datetime_local dropped). Freezing it here makes any
# base-column edit fail loudly.
EXPECTED_BASE_FIELDNAMES = [
    "audit_id",
    "parent_audit_id",
    "reqno",
    "event_seq",
    "events_in_reqno",
    "an",
    "order_datetime_utc",
    "anchor_imputed",
    "issue_datetime_local",
    "issue_units",
    "issue_units_returned",
    "issue_unit_statuses",
    "units_reserved_not_issued",
    "unit_family_mismatch",
    "linked_reqno",
    "linked_order_datetime_local",
    "linked_order_status",
    "linkage_rule",
    "linked_reqno_latest_before",
    "order_after_issue",
    "attributed_doctor_differs",
    "order_to_issue_hours",
    "declared_use_applies",
    "prior_event_cutoff_local",
    "linked_order_emrtype",
    "linked_order_bdlevelemr",
    "linked_order_rfrlct",
    "evidence_anchor_reason",
    "evidence_anchor_datetime_local",
    "reanchor_gap_hours",
    "products_ordered",
    "diagnosis_codes_n",
    "hb_anchor_datetime_local",
    "hb_anchor_reason",
    "hb_value_g_dl",
    "hb_freshness",
    "hb_source",
    "hb_delta_bypass",
    "hb_needs_review_single_low",
    "cohort_label",
    "cohort_threshold",
    "cohort_evidence_code",
    "cohort_evidence_name",
    "procedure_proximity_hours",
    "upcoming_procedure_hours",
    "crystalloid_liters_prior_4h",
    "anc_value",
    "use_datetime_local",
    "returned_blood_datetime_local",
    "classification",
    "rationale",
    "bypass_reason",
    "component",
    "platelet_count_k_ul",
    "platelet_freshness",
    "platelet_anchor_datetime_local",
]

EXPECTED_RETURNS_FIELDNAMES = [
    "returns_disposition",
    "returns_units_total",
    "returns_units_returned",
    "returns_units_transfused",
    "returns_ordered_unit_amount",
    "returns_ledger_complete",
]


def _load_run_pipeline() -> ModuleType:
    pilot_dir = Path(__file__).resolve().parents[2] / "scripts" / "pilot"
    if str(pilot_dir) not in sys.path:
        sys.path.insert(0, str(pilot_dir))
    path = pilot_dir / "run_pipeline.py"
    spec = importlib.util.spec_from_file_location("pilot_run_pipeline", path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_base_report_schema_is_frozen() -> None:
    mod = _load_run_pipeline()
    assert mod.REPORT_FIELDNAMES == EXPECTED_BASE_FIELDNAMES


def test_returns_fieldnames_are_exact() -> None:
    mod = _load_run_pipeline()
    assert mod.RETURNS_LEDGER_FIELDNAMES == EXPECTED_RETURNS_FIELDNAMES


def test_returns_and_base_fieldnames_are_disjoint() -> None:
    mod = _load_run_pipeline()
    assert set(mod.REPORT_FIELDNAMES).isdisjoint(mod.RETURNS_LEDGER_FIELDNAMES)


def test_base_schema_carries_no_returns_columns() -> None:
    # Flag-off byte identity: none of the returns_* columns may leak into the
    # base schema.
    mod = _load_run_pipeline()
    assert not any(name.startswith("returns_") for name in mod.REPORT_FIELDNAMES)
    assert "returned_blood_datetime_local" in mod.REPORT_FIELDNAMES
