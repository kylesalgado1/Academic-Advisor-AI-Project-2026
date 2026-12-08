"""Degree plan: audits, combined major + minor plans, and plan changes.

:class:`DegreePlanService` audits a student's earned credit against the
selected plan (major, optional minor, general education, graduation rules)
with the pure ``audit`` engine, returns the combined plan with separate
progress and the single course graph of the ``roadmap`` component, previews
a plan change (major, catalog year, adding, changing, or removing the minor)
side by side with structured conflicts and unresolved policy questions, and
applies it as one atomic setting update plus re-evaluation, storing the new
audit as a snapshot (idempotently, when the confirmation carries an
idempotency key). Academic history is never rewritten by a plan change.
"""

from academic_advisor.services.degree_plan.commands import (
    AddMinor,
    ChangeCatalogYear,
    ChangeMajor,
    ChangeMinor,
    MinorChangeCommand,
    PlanChangeChannel,
    PlanChangeCommand,
    PlanCommandKind,
    RemoveMinor,
    command_json,
)
from academic_advisor.services.degree_plan.errors import PlanConflictError
from academic_advisor.services.degree_plan.service import (
    PLAN_CHANGE_SCHEMA,
    DegreePlanService,
    combined_plan,
)
from academic_advisor.services.degree_plan.views import (
    ApplicabilityChange,
    CombinedPlan,
    CombinedPlanSnapshot,
    MinorOption,
    PlanChangeOutcome,
    PlanChangePreview,
    RecordSummary,
)

__all__ = [
    "PLAN_CHANGE_SCHEMA",
    "AddMinor",
    "ApplicabilityChange",
    "ChangeCatalogYear",
    "ChangeMajor",
    "ChangeMinor",
    "CombinedPlan",
    "CombinedPlanSnapshot",
    "DegreePlanService",
    "MinorChangeCommand",
    "MinorOption",
    "PlanChangeChannel",
    "PlanChangeCommand",
    "PlanChangeOutcome",
    "PlanChangePreview",
    "PlanCommandKind",
    "PlanConflictError",
    "RecordSummary",
    "RemoveMinor",
    "combined_plan",
    "command_json",
]
