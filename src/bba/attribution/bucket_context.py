"""Where each department's ranked-bucket events were requested from.

A department rate alone hides where its events came from (owner review,
2026-11-29): anaesthesia's inappropriate events mostly come from one
surgical ICU its residents cover. For each department this names the
requesting unit most bucket events came from and how many, then how many
came from how many other units, so the remainder is never hidden. It
aggregates over the same events and attribution chain as the department
scorecards, so the counts always sum to the row's ``bucket_count``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from bba.attribution.models import (
    UNATTRIBUTED_DEPARTMENT_ID,
    Bucket,
    DoctorRecord,
    EventVerdict,
)
from bba.attribution.order_doctor_map import attributed_department

# Mirrors the scorecard counters: PREOP_OVER_RESERVATION folds into
# inappropriate (#162), unresolved = needs-review + insufficient-evidence.
BUCKET_VERDICTS: Mapping[Bucket, frozenset[str]] = {
    "appropriate": frozenset({"APPROPRIATE"}),
    "inappropriate": frozenset({"INAPPROPRIATE", "PREOP_OVER_RESERVATION"}),
    "unresolved": frozenset({"NEEDS_REVIEW", "INSUFFICIENT_EVIDENCE"}),
}


class GroupBucketContext(BaseModel):
    """The main requesting unit of a group's bucket events, and the rest."""

    model_config = ConfigDict(frozen=True)

    top_unit: str = ""
    top_unit_count: int = Field(default=0, ge=0)
    other_unit_events: int = Field(default=0, ge=0)
    other_unit_count: int = Field(default=0, ge=0)


def top_unit(unit_counts: Counter[str]) -> tuple[str, int]:
    """Most events first, then unit code, so ties render byte-stable."""
    if not unit_counts:
        return "", 0
    return min(unit_counts.items(), key=lambda kv: (-kv[1], kv[0]))


def aggregate_department_bucket_context(
    verdicts: Sequence[EventVerdict],
    reqno_to_doctor: Mapping[str, str],
    dct_registry: Mapping[str, DoctorRecord],
    bucket: Bucket,
) -> Mapping[str, GroupBucketContext]:
    """Bucket unit context per department (same key as the department scorecards)."""
    in_bucket = BUCKET_VERDICTS[bucket]
    units: dict[str, Counter[str]] = {}
    for event in verdicts:
        if event.verdict not in in_bucket:
            continue
        record = attributed_department(event, reqno_to_doctor, dct_registry)
        department = (
            record.deptlct if record is not None else UNATTRIBUTED_DEPARTMENT_ID
        )
        units.setdefault(department, Counter())[event.requesting_unit] += 1
    out: dict[str, GroupBucketContext] = {}
    for department, unit_counts in units.items():
        unit, count = top_unit(unit_counts)
        out[department] = GroupBucketContext(
            top_unit=unit,
            top_unit_count=count,
            other_unit_events=sum(unit_counts.values()) - count,
            other_unit_count=len(unit_counts) - 1,
        )
    return out
