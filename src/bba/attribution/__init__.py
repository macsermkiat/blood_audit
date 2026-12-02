"""Ordering-doctor / department attribution and appropriateness ranking.

Feature 2: rank the top-10 ordering doctors and departments by
blood-order appropriateness in three buckets (Appropriate /
Inappropriate / Unresolved). Attribution is ``BDVST.DCTREQ`` →
``DCT.csv``; the verdict source is swappable (:data:`VerdictSource`) —
the current build ranks on the 300-case human review, the next build
swaps in full-cohort pipeline verdicts without touching anything else.
"""

from __future__ import annotations

from bba.attribution.bucket_context import (
    GroupBucketContext,
    aggregate_department_bucket_context,
)
from bba.attribution.dct_registry import load_dct_registry
from bba.attribution.doctor_list import DoctorListRow, build_doctor_list
from bba.attribution.doctor_list_outputs import write_doctor_list_csv
from bba.attribution.lab_stats import (
    GroupLabStats,
    OrderLabValue,
    aggregate_department_lab_stats,
    aggregate_doctor_lab_stats,
    load_order_labs,
)
from bba.attribution.models import (
    UNATTRIBUTED_DEPARTMENT_ID,
    UNATTRIBUTED_DOCTOR_ID,
    Bucket,
    BucketTotals,
    Dimension,
    DoctorRecord,
    EventVerdict,
    RankedRow,
    RankingResult,
    RankingTable,
)
from bba.attribution.order_doctor_map import (
    attributed_department,
    attributed_doctor,
    load_reqno_to_doctor,
    load_reqno_to_unit,
)
from bba.attribution.outputs import (
    RANKING_CSV_COLUMNS,
    write_ranking_csv,
    write_rankings_html,
)
from bba.attribution.pipeline import build_rankings
from bba.attribution.ranking import (
    DEFAULT_MIN_ORDERS,
    DEFAULT_TOP_N,
    rank_department_scorecards,
    rank_doctor_scorecards,
    rank_top_n,
)
from bba.attribution.resolvers import (
    SupportsReqno,
    make_physician_resolver,
    make_ward_resolver,
)
from bba.attribution.scorecards import (
    build_department_scorecards,
    build_doctor_scorecards,
)
from bba.attribution.verdicts import (
    HUMAN_LABEL_TO_CLASSIFICATION,
    SupportsVerdict,
    VerdictProjector,
    VerdictReconciliation,
    VerdictSource,
    human_label_verdict_source,
    needs_review_verdict_projector,
    pipeline_verdict_source,
    reconcile_verdict_sources,
    strict_verdict_projector,
)


__all__ = [
    "Bucket",
    "BucketTotals",
    "DEFAULT_MIN_ORDERS",
    "DEFAULT_TOP_N",
    "Dimension",
    "DoctorListRow",
    "DoctorRecord",
    "EventVerdict",
    "GroupBucketContext",
    "GroupLabStats",
    "HUMAN_LABEL_TO_CLASSIFICATION",
    "OrderLabValue",
    "RANKING_CSV_COLUMNS",
    "RankedRow",
    "RankingResult",
    "RankingTable",
    "SupportsReqno",
    "SupportsVerdict",
    "UNATTRIBUTED_DEPARTMENT_ID",
    "UNATTRIBUTED_DOCTOR_ID",
    "VerdictProjector",
    "VerdictReconciliation",
    "VerdictSource",
    "aggregate_department_bucket_context",
    "aggregate_department_lab_stats",
    "aggregate_doctor_lab_stats",
    "attributed_department",
    "attributed_doctor",
    "build_department_scorecards",
    "build_doctor_list",
    "build_doctor_scorecards",
    "build_rankings",
    "human_label_verdict_source",
    "load_dct_registry",
    "load_order_labs",
    "load_reqno_to_doctor",
    "load_reqno_to_unit",
    "make_physician_resolver",
    "make_ward_resolver",
    "needs_review_verdict_projector",
    "pipeline_verdict_source",
    "rank_department_scorecards",
    "rank_doctor_scorecards",
    "rank_top_n",
    "reconcile_verdict_sources",
    "strict_verdict_projector",
    "write_doctor_list_csv",
    "write_ranking_csv",
    "write_rankings_html",
]
