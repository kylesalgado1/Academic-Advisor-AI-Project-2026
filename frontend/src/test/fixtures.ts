/**
 * SYNTHETIC API payloads for frontend tests, captured from the real backend
 * over its synthetic test catalog (see fixtures/README.md). Each accessor
 * returns a fresh deep copy, so a test may change it freely.
 */
import type {
  AdvisorReplyResponse,
  AssistantStatusResponse,
  CitationListResponse,
  CourseCommandBatchOutcomeResponse,
  CourseCommandBatchPreviewResponse,
  CourseCommandOutcomeResponse,
  CourseCommandPreviewResponse,
  MinorOptionListResponse,
  OnboardingSnapshotModel,
  PlanChangeOutcomeResponse,
  PlanChangePreviewResponse,
  ProfileListResponse,
  ProposalStateModel,
  ProgramListResponse,
  RoadmapResponse,
  StartingPointListResponse,
  UniversityListResponse,
} from '../api/generated/contract.ts'
import commandCancelReverse from './fixtures/command-cancel-reverse.json'
import commandOutcomeMark from './fixtures/command-outcome-mark.json'
import commandPreviewLocked from './fixtures/command-preview-locked.json'
import commandPreviewMark from './fixtures/command-preview-mark.json'
import commandPreviewReverse from './fixtures/command-preview-reverse.json'
import majors from './fixtures/majors.json'
import minorOptions from './fixtures/minor-options.json'
import minorOptionsWithoutMajor from './fixtures/minor-options-without-major.json'
import planOutcome from './fixtures/plan-outcome.json'
import planOutcomeMinor from './fixtures/plan-outcome-minor.json'
import planPreview from './fixtures/plan-preview.json'
import planPreviewMinor from './fixtures/plan-preview-minor.json'
import profiles from './fixtures/profiles.json'
import roadmapAfterChange from './fixtures/roadmap-after-change.json'
import roadmap from './fixtures/roadmap.json'
import roadmapPlacement from './fixtures/roadmap-placement.json'
import roadmapShapes from './fixtures/roadmap-shapes.json'
import roadmapShapesMarked from './fixtures/roadmap-shapes-marked.json'
import roadmapWithMinor from './fixtures/roadmap-with-minor.json'
import advisorLocked from './fixtures/advisor-locked.json'
import advisorLockedChecked from './fixtures/advisor-locked-checked.json'
import advisorSwitch from './fixtures/advisor-switch.json'
import advisorProposalCompleted from './fixtures/advisor-proposal-completed.json'
import advisorProposalLocked from './fixtures/advisor-proposal-locked.json'
import advisorProposalMinor from './fixtures/advisor-proposal-minor.json'
import advisorProposalExperience from './fixtures/advisor-proposal-experience.json'
import assistantStatusAvailable from './fixtures/assistant-status-available.json'
import assistantStatusModelMissing from './fixtures/assistant-status-model-missing.json'
import assistantStatusUnavailable from './fixtures/assistant-status-unavailable.json'
import chatBatchCancel from './fixtures/chat-batch-cancel.json'
import chatBatchOutcome from './fixtures/chat-batch-outcome.json'
import chatBatchPreview from './fixtures/chat-batch-preview.json'
import chatBatchPreviewPartial from './fixtures/chat-batch-preview-partial.json'
import chatPlanOutcome from './fixtures/chat-plan-outcome.json'
import chatPlanPreview from './fixtures/chat-plan-preview.json'
import chatReplyCourses from './fixtures/chat-reply-courses.json'
import chatReplyMinor from './fixtures/chat-reply-minor.json'
import chatReplyPartial from './fixtures/chat-reply-partial.json'
import chatReplyUnavailable from './fixtures/chat-reply-unavailable.json'
import chatReplyUnclear from './fixtures/chat-reply-unclear.json'
import chatRoadmap from './fixtures/chat-roadmap.json'
import chatRoadmapAfter from './fixtures/chat-roadmap-after.json'
import chatRoadmapMinor from './fixtures/chat-roadmap-minor.json'
import chatSnapshot from './fixtures/chat-snapshot.json'
import journeyBatchOutcome from './fixtures/journey-batch-outcome.json'
import journeyBatchPreview from './fixtures/journey-batch-preview.json'
import journeyOptions from './fixtures/journey-options.json'
import journeyOptionsMath from './fixtures/journey-options-math.json'
import journeyOptionsRemoved from './fixtures/journey-options-removed.json'
import journeyOutcomeAdd from './fixtures/journey-outcome-add.json'
import journeyOutcomeRemove from './fixtures/journey-outcome-remove.json'
import journeyPreviewAdd from './fixtures/journey-preview-add.json'
import journeyPreviewRemove from './fixtures/journey-preview-remove.json'
import journeyReplyCourse from './fixtures/journey-reply-course.json'
import journeyReplyLocked from './fixtures/journey-reply-locked.json'
import journeyReplyQuestion from './fixtures/journey-reply-question.json'
import journeyRoadmap from './fixtures/journey-roadmap.json'
import journeyRoadmapChat from './fixtures/journey-roadmap-chat.json'
import journeyRoadmapMath from './fixtures/journey-roadmap-math.json'
import journeyRoadmapRemoved from './fixtures/journey-roadmap-removed.json'
import journeySnapshot from './fixtures/journey-snapshot.json'
import selectorCitations from './fixtures/selector-citations.json'
import selectorMajors from './fixtures/selector-majors.json'
import selectorCommandOutcomeMark from './fixtures/selector-command-outcome-mark.json'
import selectorCommandPreviewMark from './fixtures/selector-command-preview-mark.json'
import selectorOptions from './fixtures/selector-options.json'
import selectorOptionsMath from './fixtures/selector-options-math.json'
import selectorOutcomeAdd from './fixtures/selector-outcome-add.json'
import selectorOutcomeChange from './fixtures/selector-outcome-change.json'
import selectorOutcomeHealth from './fixtures/selector-outcome-health.json'
import selectorOutcomeRemove from './fixtures/selector-outcome-remove.json'
import selectorPreviewAdd from './fixtures/selector-preview-add.json'
import selectorPreviewChange from './fixtures/selector-preview-change.json'
import selectorPreviewHealth from './fixtures/selector-preview-health.json'
import selectorPreviewMajor from './fixtures/selector-preview-major.json'
import selectorPreviewMajorBlocked from './fixtures/selector-preview-major-blocked.json'
import selectorPreviewRemove from './fixtures/selector-preview-remove.json'
import selectorRoadmap from './fixtures/selector-roadmap.json'
import selectorRoadmapMarked from './fixtures/selector-roadmap-marked.json'
import selectorRoadmapHealth from './fixtures/selector-roadmap-health.json'
import selectorRoadmapMath from './fixtures/selector-roadmap-math.json'
import selectorRoadmapRemoved from './fixtures/selector-roadmap-removed.json'
import selectorRoadmapStats from './fixtures/selector-roadmap-stats.json'
import selectorSnapshot from './fixtures/selector-snapshot.json'
import selectorUniversities from './fixtures/selector-universities.json'
import snapshotCatalogYear from './fixtures/snapshot-catalog-year.json'
import snapshotComplete from './fixtures/snapshot-complete.json'
import snapshotEditing from './fixtures/snapshot-editing.json'
import snapshotHistoryNone from './fixtures/snapshot-history-none.json'
import snapshotMajor from './fixtures/snapshot-major.json'
import snapshotMinorNone from './fixtures/snapshot-minor-none.json'
import snapshotNew from './fixtures/snapshot-new.json'
import snapshotPlacement from './fixtures/snapshot-placement.json'
import snapshotPlacementComplete from './fixtures/snapshot-placement-complete.json'
import snapshotPlacementMajor from './fixtures/snapshot-placement-major.json'
import snapshotReview from './fixtures/snapshot-review.json'
import snapshotShapes from './fixtures/snapshot-shapes.json'
import snapshotStartingCourse from './fixtures/snapshot-starting-course.json'
import snapshotStartingPoints from './fixtures/snapshot-starting-points.json'
import snapshotWithHistory from './fixtures/snapshot-with-history.json'
import snapshotWithMinor from './fixtures/snapshot-with-minor.json'
import startingPoints from './fixtures/starting-points.json'
import startingPointsChosen from './fixtures/starting-points-chosen.json'
import universities from './fixtures/universities.json'

/** Mutable deep copy of a readonly API type (tests edit fixtures in place). */
export type Draft<T> = T extends readonly (infer U)[]
  ? Draft<U>[]
  : T extends object
    ? { -readonly [K in keyof T]: Draft<T[K]> }
    : T

function copy<T>(value: unknown): Draft<T> {
  return structuredClone(value) as Draft<T>
}

export const fixtures = {
  universities: () => copy<UniversityListResponse>(universities),
  majors: () => copy<ProgramListResponse>(majors),
  /** One returning student whose setup is complete (the fixture student). */
  profiles: () => {
    const list = copy<ProfileListResponse>(profiles)
    return { profiles: list.profiles.filter((item) => item.student_id === snapshotComplete.student_id) }
  },
  snapshotNew: () => copy<OnboardingSnapshotModel>(snapshotNew),
  snapshotCatalogYear: () => copy<OnboardingSnapshotModel>(snapshotCatalogYear),
  snapshotMajor: () => copy<OnboardingSnapshotModel>(snapshotMajor),
  /** After answering "no minor". */
  snapshotMinorNone: () => copy<OnboardingSnapshotModel>(snapshotMinorNone),
  /** After a planned start at SYN 20 and "not sure" for SYNM. */
  snapshotStartingPoints: () => copy<OnboardingSnapshotModel>(snapshotStartingPoints),
  /** After answering "nothing to report" for the history. */
  snapshotHistoryNone: () => copy<OnboardingSnapshotModel>(snapshotHistoryNone),
  snapshotWithHistory: () => copy<OnboardingSnapshotModel>(snapshotWithHistory),
  snapshotComplete: () => copy<OnboardingSnapshotModel>(snapshotComplete),
  /** Minors of the catalog year with the computing major chosen (selectable). */
  minorOptions: () => copy<MinorOptionListResponse>(minorOptions),
  /** The same minors before a major is chosen (not selectable: `major_required`). */
  minorOptionsWithoutMajor: () => copy<MinorOptionListResponse>(minorOptionsWithoutMajor),
  startingPoints: () => copy<StartingPointListResponse>(startingPoints),
  roadmap: () => copy<RoadmapResponse>(roadmap),
  roadmapAfterChange: () => copy<RoadmapResponse>(roadmapAfterChange),
  roadmapWithMinor: () => copy<RoadmapResponse>(roadmapWithMinor),
  planPreview: () => copy<PlanChangePreviewResponse>(planPreview),
  planOutcome: () => copy<PlanChangeOutcomeResponse>(planOutcome),
  planPreviewMinor: () => copy<PlanChangePreviewResponse>(planPreviewMinor),
  planOutcomeMinor: () => copy<PlanChangeOutcomeResponse>(planOutcomeMinor),
  /** The main student after the minor was added by a confirmed plan change. */
  snapshotWithMinor: () => copy<OnboardingSnapshotModel>(snapshotWithMinor),
  /**
   * The placement student (the brief's Calculus II case, as SYNM 30/31): a
   * planned start at SYNM 31 ("not sure" for SYN), then a documented
   * placement into SYNM 31 with no SYNM 30 credit, completion, the roadmap,
   * and an edit session.
   */
  snapshotPlacementMajor: () => copy<OnboardingSnapshotModel>(snapshotPlacementMajor),
  snapshotStartingCourse: () => copy<OnboardingSnapshotModel>(snapshotStartingCourse),
  startingPointsChosen: () => copy<StartingPointListResponse>(startingPointsChosen),
  snapshotPlacement: () => copy<OnboardingSnapshotModel>(snapshotPlacement),
  snapshotPlacementComplete: () => copy<OnboardingSnapshotModel>(snapshotPlacementComplete),
  roadmapPlacement: () => copy<RoadmapResponse>(roadmapPlacement),
  snapshotEditing: () => copy<OnboardingSnapshotModel>(snapshotEditing),
  /** The review student: one record of every kind of history, at the review step. */
  snapshotReview: () => copy<OnboardingSnapshotModel>(snapshotReview),
  /**
   * The graph-shapes student (a separate SYNTHETIC catalog: nested AND/OR
   * rules, alternatives that are not courses, a rule pending review, a
   * same-term pair, a course shared by the major and the minor), with every
   * status: green, orange, yellow, red, and needs verification.
   */
  snapshotShapes: () => copy<OnboardingSnapshotModel>(snapshotShapes),
  roadmapShapes: () => copy<RoadmapResponse>(roadmapShapes),
  /** Preview from a node: mark SYNX 20 (available) completed with grade B. */
  commandPreviewMark: () => copy<CourseCommandPreviewResponse>(commandPreviewMark),
  /** That change confirmed. */
  commandOutcomeMark: () => copy<CourseCommandOutcomeResponse>(commandOutcomeMark),
  /** The roadmap after it (SYNX 20 green; SYNX 30 and SYNX 31 unlocked). */
  roadmapShapesMarked: () => copy<RoadmapResponse>(roadmapShapesMarked),
  /** Preview: undo SYNX 10, which needs consent to reset SYNX 20 with it. */
  commandPreviewReverse: () => copy<CourseCommandPreviewResponse>(commandPreviewReverse),
  commandCancelReverse: () => copy<ProposalStateModel>(commandCancelReverse),
  /** Preview: mark SYNX 40 (locked) completed, refused with no confirmation. */
  commandPreviewLocked: () => copy<CourseCommandPreviewResponse>(commandPreviewLocked),
  /**
   * The minor-selector student (a third SYNTHETIC catalog): the computing
   * major without a minor; SYNR 31 and SYNE 5 are completed but not applied.
   */
  selectorSnapshot: () => copy<OnboardingSnapshotModel>(selectorSnapshot),
  selectorRoadmap: () => copy<RoadmapResponse>(selectorRoadmap),
  /** Every SYNTHETIC university with its catalog years, as the selector student sees them. */
  selectorUniversities: () => copy<UniversityListResponse>(selectorUniversities),
  /** The computing and health majors of catalog year 2094. */
  selectorMajors: () => copy<ProgramListResponse>(selectorMajors),
  /** Mathematics (verified, selectable), Physics (unavailable), Statistics (pending review). */
  selectorOptions: () => copy<MinorOptionListResponse>(selectorOptions),
  /** The source citations of those three minors' program editions. */
  selectorCitations: () => copy<CitationListResponse>(selectorCitations),
  /** Preview: add the mathematics minor (SYNR 30 shared by policy, SYNR 31 counts, 9 -> 12 units). */
  selectorPreviewAdd: () => copy<PlanChangePreviewResponse>(selectorPreviewAdd),
  selectorOutcomeAdd: () => copy<PlanChangeOutcomeResponse>(selectorOutcomeAdd),
  /** With the mathematics minor: SYNR 30 once in the shared band, SYNR 40/41 added. */
  selectorRoadmapMath: () => copy<RoadmapResponse>(selectorRoadmapMath),
  selectorOptionsMath: () => copy<MinorOptionListResponse>(selectorOptionsMath),
  /** Preview: switch to the health major, keeping the mathematics minor (allowed). */
  selectorPreviewMajor: () => copy<PlanChangePreviewResponse>(selectorPreviewMajor),
  /** Preview: change to the statistics minor (pending review, policy questions unresolved). */
  selectorPreviewChange: () => copy<PlanChangePreviewResponse>(selectorPreviewChange),
  selectorOutcomeChange: () => copy<PlanChangeOutcomeResponse>(selectorOutcomeChange),
  /** With the statistics minor: undecided work needs review. */
  selectorRoadmapStats: () => copy<RoadmapResponse>(selectorRoadmapStats),
  /** Preview: switch to the health major with the statistics minor (prohibited). */
  selectorPreviewMajorBlocked: () => copy<PlanChangePreviewResponse>(selectorPreviewMajorBlocked),
  /** Preview: remove the statistics minor. */
  selectorPreviewRemove: () => copy<PlanChangePreviewResponse>(selectorPreviewRemove),
  selectorOutcomeRemove: () => copy<PlanChangeOutcomeResponse>(selectorOutcomeRemove),
  /** After removing the minor again: the same statuses as before it was added. */
  selectorRoadmapRemoved: () => copy<RoadmapResponse>(selectorRoadmapRemoved),
  /** With the mathematics minor added again: preview from a node, mark SYNR 40 completed. */
  selectorCommandPreviewMark: () => copy<CourseCommandPreviewResponse>(selectorCommandPreviewMark),
  selectorCommandOutcomeMark: () => copy<CourseCommandOutcomeResponse>(selectorCommandOutcomeMark),
  /** After it: SYNR 40 counts toward the minor, whose requirements are all met. */
  selectorRoadmapMarked: () => copy<RoadmapResponse>(selectorRoadmapMarked),
  /** Preview (from that roadmap): switch to the health major, keeping the mathematics minor. */
  selectorPreviewHealth: () => copy<PlanChangePreviewResponse>(selectorPreviewHealth),
  selectorOutcomeHealth: () => copy<PlanChangeOutcomeResponse>(selectorOutcomeHealth),
  /**
   * With the health major: SYNC 10 stays completed but no longer counts
   * (green to orange), SYNC 20/30 leave, SYNP 10/20 join, and SYNR 30 stays
   * in the minor only (no longer shared).
   */
  selectorRoadmapHealth: () => copy<RoadmapResponse>(selectorRoadmapHealth),
  /**
   * Advisor replies for the selector student at its first stage (computing
   * major, no minor). The local model is a SYNTHETIC stand-in: offline, or one
   * checked wording.
   */
  advisorLocked: () => copy<AdvisorReplyResponse>(advisorLocked),
  advisorLockedChecked: () => copy<AdvisorReplyResponse>(advisorLockedChecked),
  advisorSwitch: () => copy<AdvisorReplyResponse>(advisorSwitch),
  advisorProposalCompleted: () => copy<AdvisorReplyResponse>(advisorProposalCompleted),
  advisorProposalLocked: () => copy<AdvisorReplyResponse>(advisorProposalLocked),
  advisorProposalMinor: () => copy<AdvisorReplyResponse>(advisorProposalMinor),
  advisorProposalExperience: () => copy<AdvisorReplyResponse>(advisorProposalExperience),
  /**
   * The chat student (a second minor-selector student): chat requests read by
   * the scripted local model or, with it offline, the fixed phrase rules;
   * previewed and confirmed through the shared course-command and plan-change
   * services. Before: SYNC 20 and SYNG 2 available, SYNC 30 locked.
   */
  chatSnapshot: () => copy<OnboardingSnapshotModel>(chatSnapshot),
  chatRoadmap: () => copy<RoadmapResponse>(chatRoadmap),
  /** "I completed SYNC 20 and SYNG 2", read by the local model: both ready. */
  chatReplyCourses: () => copy<AdvisorReplyResponse>(chatReplyCourses),
  /** "I completed SYNC 20 and SYNC 30" (model offline, rules): SYNC 30 is locked. */
  chatReplyPartial: () => copy<AdvisorReplyResponse>(chatReplyPartial),
  /** "I finished SYNTHETIC Programming": which course? (candidates) */
  chatReplyUnclear: () => copy<AdvisorReplyResponse>(chatReplyUnclear),
  /** A statement only the (offline) model could read: chat requests unavailable. */
  chatReplyUnavailable: () => copy<AdvisorReplyResponse>(chatReplyUnavailable),
  chatBatchPreview: () => copy<CourseCommandBatchPreviewResponse>(chatBatchPreview),
  chatBatchPreviewPartial: () => copy<CourseCommandBatchPreviewResponse>(chatBatchPreviewPartial),
  chatBatchCancel: () => copy<ProposalStateModel>(chatBatchCancel),
  chatBatchOutcome: () => copy<CourseCommandBatchOutcomeResponse>(chatBatchOutcome),
  /** After the chat confirmation: SYNC 20 and SYNG 2 completed, SYNC 30 available. */
  chatRoadmapAfter: () => copy<RoadmapResponse>(chatRoadmapAfter),
  /** "Add a math minor" after that, read by the local model. */
  chatReplyMinor: () => copy<AdvisorReplyResponse>(chatReplyMinor),
  chatPlanPreview: () => copy<PlanChangePreviewResponse>(chatPlanPreview),
  chatPlanOutcome: () => copy<PlanChangeOutcomeResponse>(chatPlanOutcome),
  chatRoadmapMinor: () => copy<RoadmapResponse>(chatRoadmapMinor),
  /**
   * The local AI advisor's status (`GET /health/assistant`) in three SYNTHETIC
   * situations: Ollama not installed, both models installed, the chat model missing.
   */
  assistantStatusUnavailable: () => copy<AssistantStatusResponse>(assistantStatusUnavailable),
  assistantStatusAvailable: () => copy<AssistantStatusResponse>(assistantStatusAvailable),
  assistantStatusModelMissing: () => copy<AssistantStatusResponse>(assistantStatusModelMissing),
  /**
   * The journey student (a third minor-selector student; the local model is
   * offline throughout): computing major without a minor, then the mathematics
   * minor added (SYNR 30 shared), "I completed SYNR 41" from chat (read by the
   * fixed rules) confirmed, a refused request for the locked SYNC 30, and the
   * minor removed again (SYNR 31 and SYNR 41 stay completed, now not applied).
   */
  journeySnapshot: () => copy<OnboardingSnapshotModel>(journeySnapshot),
  journeyRoadmap: () => copy<RoadmapResponse>(journeyRoadmap),
  journeyOptions: () => copy<MinorOptionListResponse>(journeyOptions),
  journeyPreviewAdd: () => copy<PlanChangePreviewResponse>(journeyPreviewAdd),
  journeyOutcomeAdd: () => copy<PlanChangeOutcomeResponse>(journeyOutcomeAdd),
  journeyRoadmapMath: () => copy<RoadmapResponse>(journeyRoadmapMath),
  journeyOptionsMath: () => copy<MinorOptionListResponse>(journeyOptionsMath),
  journeyReplyCourse: () => copy<AdvisorReplyResponse>(journeyReplyCourse),
  journeyBatchPreview: () => copy<CourseCommandBatchPreviewResponse>(journeyBatchPreview),
  journeyBatchOutcome: () => copy<CourseCommandBatchOutcomeResponse>(journeyBatchOutcome),
  journeyRoadmapChat: () => copy<RoadmapResponse>(journeyRoadmapChat),
  journeyReplyLocked: () => copy<AdvisorReplyResponse>(journeyReplyLocked),
  journeyReplyQuestion: () => copy<AdvisorReplyResponse>(journeyReplyQuestion),
  journeyPreviewRemove: () => copy<PlanChangePreviewResponse>(journeyPreviewRemove),
  journeyOutcomeRemove: () => copy<PlanChangeOutcomeResponse>(journeyOutcomeRemove),
  journeyRoadmapRemoved: () => copy<RoadmapResponse>(journeyRoadmapRemoved),
  journeyOptionsRemoved: () => copy<MinorOptionListResponse>(journeyOptionsRemoved),
}

/** The synthetic student of the main snapshots, roadmaps, and plan changes. */
export const STUDENT_ID = snapshotComplete.student_id
/** The placement student (Calculus II placement without Calculus I credit). */
export const PLACEMENT_STUDENT_ID = snapshotPlacement.student_id
/** The review student (every kind of history). */
export const REVIEW_STUDENT_ID = snapshotReview.student_id
/** The graph-shapes student (major + minor on the SYNTHETIC graph-shapes catalog). */
export const SHAPES_STUDENT_ID = snapshotShapes.student_id
/** The minor-selector student (computing major, optional minor, SYNTHETIC catalog year 2094). */
export const SELECTOR_STUDENT_ID = selectorSnapshot.student_id
/** The chat student (a second minor-selector student, for chat-driven changes). */
export const CHAT_STUDENT_ID = chatSnapshot.student_id
/** The journey student (a third minor-selector student, for the acceptance journey). */
export const JOURNEY_STUDENT_ID = journeySnapshot.student_id
