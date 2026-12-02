"""Every ordering doctor, one row each, built to be read person by person.

The owner needs an individual list; a council review (2026-11-30) found a
plain rank by rate unfair to trainees for four reasons, and each has a
counter here:

- A rank on 10-30 events labels noise. Rows carry the Wilson 95% range and
  are sorted by excess inappropriate events, with no rank number; a doctor
  is marked above expected only with enough events and a range clear of
  their units' rate.
- The unit sets the case mix (SICU residents rotate monthly). ``expected``
  is what the doctor's own events would hold at the rate of the other
  doctors ordering from the same unit, so "worked in SICU" and "orders
  unlike SICU peers" read differently. The doctor is left out of their own
  comparison: a doctor who places most of a unit's orders would otherwise
  be compared mostly with themselves. An event whose unit is unknown, or
  whose unit had no other orderer, is compared with the rate of all other
  doctors in this audit, and the row says how many events that covers.
  Orders with no recorded doctor are nobody's peers, since they may be the
  doctor's own; with no one to compare with, ``expected`` is left empty.
- A later unit issued against an older order (``standing_order``) may have
  been decided by whoever was on duty; it is counted beside the doctor's
  rate, not in it.
- Listing only flagged doctors hides clean peers; every doctor with a
  scored event is listed.

Doctor = the person who entered the order (``BDVST.DCTREQ``); a supervising
doctor's decision is not in the data.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from bba.attribution.bucket_context import BUCKET_VERDICTS, top_unit
from bba.attribution.lab_stats import (
    GroupLabStats,
    OrderLabValue,
    aggregate_doctor_lab_stats,
    missing_lab_audit_ids,
)
from bba.attribution.models import UNATTRIBUTED_DOCTOR_ID, DoctorRecord, EventVerdict
from bba.attribution.order_doctor_map import attributed_doctor
from bba.attribution.pipeline import _require_unique_audit_ids
from bba.attribution.ranking import DEFAULT_MIN_ORDERS
from bba.eval_harness.intervals import wilson_ci

INAPPROPRIATE = BUCKET_VERDICTS["inappropriate"]
# Same denominator as the scorecards: every event except the two exempt
# dispositions.
UNSCORED = frozenset({"RETURNED_NOT_TRANSFUSED", "PERIOP_TRANSFUSION_EXEMPT"})
KNOWN_VERDICTS = UNSCORED.union(*BUCKET_VERDICTS.values())
MIN_EVENTS_TO_FLAG = DEFAULT_MIN_ORDERS


class DoctorListRow(BaseModel):
    """One ordering doctor. ``scored`` / ``inappropriate`` cover only events
    from orders the doctor placed (own or fresh order); later units issued on
    their older orders are in the ``later_issued_*`` counts."""

    model_config = ConfigDict(frozen=True)

    doctor_id: str = Field(min_length=1)
    doctor_name: str
    role: str
    department: str
    scored: int = Field(ge=0)
    inappropriate: int = Field(ge=0)
    rate_ci_low: float | None = Field(default=None, ge=0.0, le=1.0)
    rate_ci_high: float | None = Field(default=None, ge=0.0, le=1.0)
    expected: float | None = Field(default=None, ge=0.0)
    """``None`` when there is no one to compare with: the unattributed
    group, or a doctor who placed every attributed order in the audit."""
    no_peer_events: int = Field(default=0, ge=0)
    """Events whose unit is unknown or had no other orderer; their expected
    share uses the rate of all other doctors in this audit."""
    above_expected: bool
    main_unit: str
    main_unit_count: int = Field(ge=0)
    later_issued_scored: int = Field(ge=0)
    later_issued_inappropriate: int = Field(ge=0)
    owner_reviewed: int | None = Field(default=None, ge=0)
    """``None`` when no owner label file was supplied."""
    owner_confirmed: int | None = Field(default=None, ge=0)
    lab: GroupLabStats = GroupLabStats()

    @property
    def rate(self) -> float | None:
        return self.inappropriate / self.scored if self.scored else None

    @property
    def excess(self) -> float | None:
        return None if self.expected is None else self.inappropriate - self.expected


def _placed_by_doctor(event: EventVerdict) -> bool:
    return event.linkage_rule != "standing_order"


_UnitTally = tuple[Counter[str], Counter[str]]


def _tally(events: Sequence[EventVerdict]) -> _UnitTally:
    """Scored and inappropriate events per requesting unit."""
    scored: Counter[str] = Counter()
    inappropriate: Counter[str] = Counter()
    for event in events:
        scored[event.requesting_unit] += 1
        inappropriate[event.requesting_unit] += event.verdict in INAPPROPRIATE
    return scored, inappropriate


def _peer_expected(
    own: Sequence[EventVerdict], everyone: _UnitTally
) -> tuple[float | None, int]:
    """Expected inappropriate events at the other doctors' rate per unit, and
    how many of the doctor's events fell back to the rate of all other
    doctors (unit unknown, or no other doctor in it). ``None`` when there is
    no other doctor at all to fall back on."""
    all_scored, all_inapp = everyone
    own_scored, own_inapp = _tally(own)
    expected, fallback = 0.0, 0
    for unit, n in own_scored.items():
        others = all_scored[unit] - n
        if unit and others:
            expected += n * (all_inapp[unit] - own_inapp[unit]) / others
        else:
            fallback += n
    if not fallback:
        return expected, 0
    peers_n = sum(all_scored.values()) - sum(own_scored.values())
    if not peers_n:
        return None, fallback
    peers_k = sum(all_inapp.values()) - sum(own_inapp.values())
    return expected + fallback * peers_k / peers_n, fallback


def _row(
    doctor: str,
    events: Sequence[EventVerdict],
    everyone: _UnitTally,
    record: DoctorRecord | None,
    lab: GroupLabStats,
    owner_labels: Mapping[str, str] | None,
) -> DoctorListRow:
    placed = [e for e in events if _placed_by_doctor(e)]
    later = [e for e in events if not _placed_by_doctor(e)]
    flagged = [e for e in placed if e.verdict in INAPPROPRIATE]
    reviewed = (
        None
        if owner_labels is None
        else [owner_labels[e.audit_id] for e in flagged if e.audit_id in owner_labels]
    )
    n, k = len(placed), len(flagged)
    expected, no_peer = (
        (None, 0)
        if doctor == UNATTRIBUTED_DOCTOR_ID
        else _peer_expected(placed, everyone)
    )
    ci = wilson_ci(k, n) if n else None
    unit, unit_count = top_unit(Counter(e.requesting_unit for e in placed))
    return DoctorListRow(
        doctor_id=doctor,
        doctor_name=record.display_name if record and record.display_name else doctor,
        role=record.role if record else "",
        department=record.deptname if record and record.deptname else "",
        scored=n,
        inappropriate=k,
        rate_ci_low=ci.lower if ci else None,
        rate_ci_high=ci.upper if ci else None,
        expected=expected,
        no_peer_events=no_peer,
        above_expected=ci is not None
        and expected is not None
        and n >= MIN_EVENTS_TO_FLAG
        and ci.lower > expected / n,
        main_unit=unit,
        main_unit_count=unit_count,
        later_issued_scored=len(later),
        later_issued_inappropriate=sum(e.verdict in INAPPROPRIATE for e in later),
        owner_reviewed=None if reviewed is None else len(reviewed),
        owner_confirmed=None
        if reviewed is None
        else sum(label in INAPPROPRIATE for label in reviewed),
        lab=lab,
    )


def build_doctor_list(
    verdicts: Sequence[EventVerdict],
    reqno_to_doctor: Mapping[str, str],
    dct_registry: Mapping[str, DoctorRecord],
    *,
    order_labs: Mapping[str, OrderLabValue] | None = None,
    owner_labels: Mapping[str, str] | None = None,
) -> tuple[DoctorListRow, ...]:
    """Every doctor with a scored event, most excess inappropriate events first.

    ``owner_labels`` maps audit_id to a clinician's verdict; the row counts
    how many of the doctor's inappropriate events carry one and how many the
    clinician also called inappropriate (``None`` leaves both empty). Rows
    with no comparison (empty ``expected``) come last. Ties break by
    inappropriate count, then scored count (both descending), then doctor
    code. Fails loud on a
    repeated event, a verdict outside the scorecard vocabulary, or a lab
    source missing a scorable event, like :func:`build_rankings`.
    """
    _require_unique_audit_ids(verdicts)
    unknown = Counter(e.verdict for e in verdicts if e.verdict not in KNOWN_VERDICTS)
    if unknown:
        raise ValueError(
            f"verdicts outside the scorecard vocabulary: {dict(unknown)}; "
            "only final verdicts can be listed"
        )
    if order_labs is not None:
        missing = missing_lab_audit_ids(verdicts, order_labs)
        if missing:
            raise ValueError(
                f"per-event lab source has no row for {len(missing)} scorable "
                "event(s); refusing a partial trigger join"
            )
    scored = [e for e in verdicts if e.verdict not in UNSCORED]
    placed = [e for e in scored if _placed_by_doctor(e)]
    everyone = _tally(
        [
            e
            for e in placed
            if attributed_doctor(e, reqno_to_doctor) != UNATTRIBUTED_DOCTOR_ID
        ]
    )
    lab = (
        aggregate_doctor_lab_stats(placed, reqno_to_doctor, order_labs)
        if order_labs is not None
        else {}
    )
    by_doctor: dict[str, list[EventVerdict]] = defaultdict(list)
    for event in scored:
        by_doctor[attributed_doctor(event, reqno_to_doctor)].append(event)
    rows = [
        _row(
            doctor,
            events,
            everyone,
            dct_registry.get(doctor),
            lab.get(doctor, GroupLabStats()),
            owner_labels,
        )
        for doctor, events in by_doctor.items()
    ]
    return tuple(
        sorted(
            rows,
            key=lambda r: (
                r.excess is None,
                -(r.excess or 0.0),
                -r.inappropriate,
                -r.scored,
                r.doctor_id,
            ),
        )
    )
