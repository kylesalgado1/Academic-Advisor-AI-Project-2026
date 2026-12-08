/**
 * Academic Advisor HTTP API contract: TypeScript declarations of every schema
 * and operation of the backend's OpenAPI document.
 *
 * GENERATED FILE - DO NOT EDIT. Regenerate it after any API change with
 *   cd backend && .venv/bin/python -m academic_advisor.api.contract ../frontend/src/api/generated/contract.ts
 * backend/tests/test_api_contract.py fails while this file is out of date.
 */

// ---------------------------------------------------------------------------
// Schemas
// ---------------------------------------------------------------------------

/** ``none`` (nothing to report) or ``unsure``; records answer it themselves. */
export interface AcademicHistoryAnswerRequest {
  readonly answer: AnswerKind
}

export interface ActionAvailabilityModel {
  readonly action: CourseAction
  readonly code: TransitionCode
  readonly message: string
  readonly verdict: Verdict
  readonly offered: boolean
}

export type ActionStatus = 'proposed' | 'applied' | 'cancelled' | 'expired' | 'rejected'
export const ACTION_STATUS_VALUES: readonly ActionStatus[] = [
  'proposed',
  'applied',
  'cancelled',
  'expired',
  'rejected',
]

export interface AddMinorRequest {
  readonly kind: 'add_minor'
  readonly program_edition_id: number
}

export interface AdvisorFactModel {
  /** F1, F2, ...: cited by the model's statements. */
  readonly key: string
  readonly kind: FactKind
  readonly text: string
  readonly course_codes: readonly string[]
  readonly citations: readonly FactCitationModel[]
}

/** A question or a request typed in the advisor pane. */
export interface AdvisorMessageRequest {
  readonly message: string
  readonly course_id?: number | null
}

/** An explanation of a question, or a proposal for a request. */
export interface AdvisorReplyResponse {
  readonly kind: ReplyKind
  readonly message: string
  readonly interpretation: InterpretationModel
  readonly explanation: ExplanationModel | null
  readonly proposal: ProposalModel | null
}

/** What a question is about, decided by deterministic rules. */
export type AdvisorTopic = 'course' | 'major_switch' | 'minor' | 'general'
export const ADVISOR_TOPIC_VALUES: readonly AdvisorTopic[] = [
  'course',
  'major_switch',
  'minor',
  'general',
]

/** A completion downstream of a reversal: reset with it, or kept. */
export interface AffectedCompletionModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly requires: readonly string[]
  readonly before: EligibilityStatus
  readonly after: EligibilityStatus
  readonly same_term: boolean
  readonly basis: CompletionBasis
  readonly message: string
}

/** How a question was answered; ``none`` (e.g. no minor) is an answer. */
export type AnswerKind = 'provided' | 'none' | 'unsure'
export const ANSWER_KIND_VALUES: readonly AnswerKind[] = [
  'provided',
  'none',
  'unsure',
]

/** ``provided`` with a minor, or ``none`` / ``unsure`` without one. */
export interface AnswerMinorRequest {
  readonly answer: AnswerKind
  readonly program_edition_id?: number | null
}

/** Whether completed work counts toward the evaluated plan. */
export type Applicability = 'counts' | 'does_not_count' | 'undetermined'
export const APPLICABILITY_VALUES: readonly Applicability[] = [
  'counts',
  'does_not_count',
  'undetermined',
]

/** A completed course whose applicability differs under the proposed plan. */
export interface ApplicabilityChangeModel {
  readonly course_id: number
  readonly course_code: string | null
  readonly before: Applicability
  readonly after: Applicability
  readonly before_reason: AuditReason
  readonly after_reason: AuditReason
  readonly message: string
}

/** Whether the local chat model can word answers and read requests. */
export type AssistantState = 'available' | 'unavailable' | 'off'
export const ASSISTANT_STATE_VALUES: readonly AssistantState[] = [
  'available',
  'unavailable',
  'off',
]

/** Whether the optional local AI advisor can be used, and why not. */
export interface AssistantStatusResponse {
  readonly state: AssistantState
  /** What is available, or why not and the fix. */
  readonly message: string
  /** The local Ollama address that was checked. */
  readonly base_url: string
  readonly ollama: OllamaState
  /** Ollama's version, when it answered. */
  readonly version: string | null
  /** The failure as reported by the client (null when it answered). */
  readonly detail: string | null
  readonly chat_model: ModelCheckModel
  readonly embedding_model: ModelCheckModel
  readonly checked_at: string
}

export type AttemptOutcome = 'in_progress' | 'completed' | 'not_passed' | 'withdrawn' | 'incomplete'
export const ATTEMPT_OUTCOME_VALUES: readonly AttemptOutcome[] = [
  'in_progress',
  'completed',
  'not_passed',
  'withdrawn',
  'incomplete',
]

export interface AuditHistoryResponse {
  readonly runs: readonly AuditRunSummaryModel[]
}

export interface AuditIssueModel {
  readonly code: IssueCode
  readonly message: string
  readonly scope: RequirementScope | null
  readonly requirement_set_id: number | null
  readonly requirement_group_id: number | null
  readonly requirement_constraint_id: number | null
  readonly related_set_id: number | null
  readonly overlap_policy_ids: readonly number[]
}

export type AuditPurpose = 'snapshot' | 'preview'
export const AUDIT_PURPOSE_VALUES: readonly AuditPurpose[] = [
  'snapshot',
  'preview',
]

/** Why a course, credit, requirement, or constraint has its result. */
export type AuditReason =
  | 'applied_to_requirement'
  | 'no_matching_requirement'
  | 'requirement_already_met'
  | 'grade_below_minimum'
  | 'grade_not_comparable'
  | 'grade_not_recorded'
  | 'excluded_by_rule'
  | 'sharing_undetermined'
  | 'sharing_limit_reached'
  | 'unit_cap_reached'
  | 'alternative_incomplete'
  | 'equivalence_not_verified'
  | 'credit_not_evaluated'
  | 'course_not_resolved'
  | 'course_details_not_stated'
  | 'repeat_not_applied'
  | 'duplicate_credit_not_applied'
  | 'general_elective_unconfirmed'
  | 'major_not_selected'
  | 'rules_missing'
  | 'rules_pending_review'
  | 'requirement_met'
  | 'partially_met'
  | 'not_met'
  | 'pending_credit'
  | 'parts_undetermined'
  | 'rule_unstructured'
  | 'rule_malformed'
  | 'gpa_not_evaluated'
  | 'units_not_determined'
  | 'grade_minimum_applied'
  | 'unit_cap_applied'
export const AUDIT_REASON_VALUES: readonly AuditReason[] = [
  'applied_to_requirement',
  'no_matching_requirement',
  'requirement_already_met',
  'grade_below_minimum',
  'grade_not_comparable',
  'grade_not_recorded',
  'excluded_by_rule',
  'sharing_undetermined',
  'sharing_limit_reached',
  'unit_cap_reached',
  'alternative_incomplete',
  'equivalence_not_verified',
  'credit_not_evaluated',
  'course_not_resolved',
  'course_details_not_stated',
  'repeat_not_applied',
  'duplicate_credit_not_applied',
  'general_elective_unconfirmed',
  'major_not_selected',
  'rules_missing',
  'rules_pending_review',
  'requirement_met',
  'partially_met',
  'not_met',
  'pending_credit',
  'parts_undetermined',
  'rule_unstructured',
  'rule_malformed',
  'gpa_not_evaluated',
  'units_not_determined',
  'grade_minimum_applied',
  'unit_cap_applied',
]

export interface AuditResponse {
  readonly student_id: number
  readonly progress_version: number
  readonly audit: DegreeAuditModel
}

/** A stored audit snapshot (results not included). */
export interface AuditRunSummaryModel {
  readonly audit_run_id: number
  readonly purpose: AuditPurpose
  readonly action_request_id: number | null
  readonly plan: DegreePlanSpecModel
  readonly progress_version: number
  readonly engine_version: string
  readonly computed_at: string
}

export interface AuditTotalsModel {
  readonly distinct_units: UnitProgressModel
  readonly courses_counting: number
  readonly courses_not_counting: number
  readonly courses_undetermined: number
  readonly credits_undetermined: number
}

/** One course of a multi-course request (completion, start, or placement). */
export interface BatchCommandRequest {
  readonly operation: CourseOperation
  readonly course: CourseReferenceModel
}

/** One one-time token for every ready change of the request. */
export interface BatchConfirmationModel {
  readonly token: string
  readonly proposal_ids: readonly number[]
  readonly progress_version: number
  readonly expires_at: string
  readonly consent: readonly number[]
}

/** One course of a multi-course request, itemized for the preview. */
export interface BatchItemModel {
  readonly position: number
  readonly command: CommandEchoModel
  readonly resolution: CourseResolutionModel
  readonly status: BatchItemStatus
  readonly message: string
  readonly decision: CommandDecisionModel | null
  readonly status_changes: readonly StatusChangeModel[]
  readonly related_position: number | null
  readonly proposal_id: number | null
  readonly included: boolean
}

/** What happens to one course of a multi-course request when it is confirmed. */
export type BatchItemStatus = 'ready' | 'covered' | 'duplicate' | 'dependent' | 'refused' | 'unresolved'
export const BATCH_ITEM_STATUS_VALUES: readonly BatchItemStatus[] = [
  'ready',
  'covered',
  'duplicate',
  'dependent',
  'refused',
  'unresolved',
]

/** What the confirmation wrote for one change of the request. */
export interface BatchOutcomeItemModel {
  readonly proposal_id: number
  readonly operation: CourseOperation
  readonly claim: ClaimType
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly action_request_ids: readonly number[]
  readonly recorded: readonly CourseAttemptModel[]
  readonly retracted: readonly CourseAttemptModel[]
  readonly starting_course: StartingCourseModel | null
  readonly eligibility_evidence: EligibilityEvidenceModel | null
}

/** A catalog data problem (never a student's). */
export interface CatalogDiagnosticModel {
  readonly code: DiagnosticCode
  readonly severity: DiagnosticSeverity
  readonly message: string
  readonly course_version_id: number | null
  readonly course_code: string | null
  readonly node_id: number | null
  readonly related_course_version_ids: readonly number[]
}

export interface CatalogEditionDetailModel {
  readonly university: UniversityModel
  readonly edition: CatalogEditionModel
  readonly citation: CitationModel
  readonly major_count: number
  readonly minor_count: number
}

/** A catalog year of a university, named exactly as its source states it. */
export interface CatalogEditionModel {
  readonly catalog_edition_id: number
  readonly university_id: number
  readonly key: string
  readonly label: string
  readonly start_year: number
  readonly end_year: number
  readonly publication_status: PublicationStatus
  readonly published_at: string | null
  readonly provenance_id: number
}

export interface CatalogReadiness {
  readonly status: 'published' | 'empty' | 'unknown'
  readonly message: string
  readonly universities: number
  readonly published_catalog_editions: number
}

export interface CatalogYearOptionModel {
  readonly catalog_edition_id: number
  readonly key: string
  readonly label: string
  readonly start_year: number
  readonly end_year: number
  readonly publication_status: PublicationStatus
  readonly provenance_id: number
}

export interface ChangeCatalogYearRequest {
  readonly kind: 'change_catalog_year'
  readonly catalog_edition_id: number
}

/** One kind of record a confirmed command writes. */
export type ChangeKind =
  | 'record_completion'
  | 'retract_completion'
  | 'set_starting_course'
  | 'record_eligibility_evidence'
export const CHANGE_KIND_VALUES: readonly ChangeKind[] = [
  'record_completion',
  'retract_completion',
  'set_starting_course',
  'record_eligibility_evidence',
]

export interface ChangeMajorRequest {
  readonly kind: 'change_major'
  readonly program_edition_id: number
}

/** Replace the selected minor; ``replaces`` names the one the student saw. */
export interface ChangeMinorRequest {
  readonly kind: 'change_minor'
  readonly program_edition_id: number
  readonly replaces?: number | null
}

/** Which confirmation flow a chat proposal goes through. */
export type ChatActionKind = 'course_commands' | 'plan_change'
export const CHAT_ACTION_KIND_VALUES: readonly ChatActionKind[] = [
  'course_commands',
  'plan_change',
]

/** What to preview: never applied as is, and decided again by the server. */
export interface ChatActionModel {
  readonly kind: ChatActionKind
  readonly operation: CourseOperation | null
  readonly courses: readonly ChatCourseModel[]
  readonly change: ChangeMajorRequest | ChangeCatalogYearRequest | AddMinorRequest | ChangeMinorRequest | RemoveMinorRequest | null
}

/** A course of a chat action: an official id, or what to clarify. */
export interface ChatCourseModel {
  readonly course_id: number | null
  readonly code: string | null
  readonly title: string | null
}

/** How much a plan issue matters for selecting the plan. */
export type CheckSeverity = 'blocking' | 'needs_review' | 'note'
export const CHECK_SEVERITY_VALUES: readonly CheckSeverity[] = [
  'blocking',
  'needs_review',
  'note',
]

export interface ChooseCatalogYearRequest {
  readonly university_id: number
  readonly catalog_edition_id: number
}

export interface ChooseMajorRequest {
  readonly program_edition_id: number
}

export interface CitationListResponse {
  readonly citations: readonly CitationModel[]
}

/** An exact statement of an official source and its review decision. */
export interface CitationModel {
  readonly source_citation_id: number
  readonly excerpt: string
  readonly locator: string
  readonly review_decision: ReviewDecision
  readonly reviewed_by: string | null
  readonly reviewed_at: string | null
  readonly review_note: string | null
  readonly retrieval: SourceRetrievalModel
}

/**
 * The exact kind of record a command creates or changes.
 *
 * Each is a distinct category of the student-evidence vocabulary, so a
 * planned start, a placement, and a completion can never be confused.
 * Everything the planner records is self-reported.
 */
export type ClaimType =
  | 'self_reported_completion'
  | 'completion_retraction'
  | 'planned_starting_course'
  | 'self_reported_placement'
  | 'self_reported_prerequisite_waiver'
  | 'self_reported_enrollment_permission'
export const CLAIM_TYPE_VALUES: readonly ClaimType[] = [
  'self_reported_completion',
  'completion_retraction',
  'planned_starting_course',
  'self_reported_placement',
  'self_reported_prerequisite_waiver',
  'self_reported_enrollment_permission',
]

/** Why a combination has its outcome. */
export type CombinationBasis = 'policy' | 'no_policy' | 'policy_pending_review' | 'conflicting_policies'
export const COMBINATION_BASIS_VALUES: readonly CombinationBasis[] = [
  'policy',
  'no_policy',
  'policy_pending_review',
  'conflicting_policies',
]

export interface CombinationDecisionModel {
  readonly outcome: CombinationOutcome
  readonly basis: CombinationBasis
  readonly policy_ids: readonly number[]
}

/** Whether verified policies allow a major and a minor together. */
export type CombinationOutcome = 'allowed' | 'prohibited' | 'undetermined'
export const COMBINATION_OUTCOME_VALUES: readonly CombinationOutcome[] = [
  'allowed',
  'prohibited',
  'undetermined',
]

/** A plan's identity: institution, catalog year, major, optional minor. */
export interface CombinedPlanModel {
  readonly university: UniversityModel
  readonly catalog_edition: CatalogEditionModel
  readonly major: ProgramEditionModel | null
  readonly minor: ProgramEditionModel | null
  readonly spec: DegreePlanSpecModel
  readonly catalog_edition_ids: readonly number[]
}

/** A command decided by the same rules for every source. */
export interface CommandDecisionModel {
  readonly operation: CourseOperation
  readonly claim: ClaimType
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly status: DisplayStatus | null
  readonly verdict: Verdict
  readonly code: TransitionCode | RecordCode
  readonly message: string
  readonly eligibility: EligibilityResultModel | null
  readonly completion: CourseCompletionModel | null
  readonly changes: readonly PlannedChangeModel[]
  readonly consent: readonly number[]
  readonly kept: readonly AffectedCompletionModel[]
  readonly notices: readonly string[]
  readonly allowed: boolean
  readonly confirmable: boolean
  /** What kind of record it is, in words (self-reported, never credit...). */
  readonly claim_label: string
}

/** The command as the server understood it (no free text echoed). */
export interface CommandEchoModel {
  readonly operation: CourseOperation
  readonly claim: ClaimType
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly evidence_kind: EligibilityEvidenceKind | null
  readonly placement_code: string | null
}

/** Where a command comes from; it labels the records, never the rules. */
export type CommandSource = 'node' | 'chat'
export const COMMAND_SOURCE_VALUES: readonly CommandSource[] = [
  'node',
  'chat',
]

/** What a recorded completion rests on; shown next to its status. */
export type CompletionBasis = 'self_reported' | 'verified' | 'external_credit'
export const COMPLETION_BASIS_VALUES: readonly CompletionBasis[] = [
  'self_reported',
  'verified',
  'external_credit',
]

export interface CompletionRecordModel {
  readonly kind: EvidenceKind
  readonly record_id: number
  readonly verification: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly equivalence: EquivalenceStatus | null
  readonly is_verified_completion: boolean
  readonly is_self_reported_attempt: boolean
}

/** A placement, permission, class-standing, or other stated condition. */
export interface ConditionRequisiteModel {
  readonly node_id: number
  readonly position: number
  readonly kind: 'placement' | 'permission' | 'standing' | 'other'
  readonly condition_code: string | null
  readonly condition_text: string
}

/** The one-time permission to apply exactly one previewed change. */
export interface ConfirmationModel {
  readonly token: string
  readonly proposal_id: number
  readonly progress_version: number
  readonly expires_at: string
  readonly consent: readonly number[]
}

export interface ConstraintAuditModel {
  readonly requirement_constraint_id: number
  readonly kind: RequirementConstraintKind
  readonly role: ConstraintRole
  readonly grade_value: Grade | null
  readonly review_status: ReviewStatus
  readonly source_text: string
  readonly provenance_id: number
  readonly status: RequirementResultStatus | null
  readonly reason: AuditReason
  readonly units: UnitProgressModel | null
  readonly message: string
}

/** What a source-stated constraint does in the audit. */
export type ConstraintRole =
  | 'grade_minimum'
  | 'unit_threshold'
  | 'unit_cap'
  | 'gpa_minimum'
  | 'pending_review'
export const CONSTRAINT_ROLE_VALUES: readonly ConstraintRole[] = [
  'grade_minimum',
  'unit_threshold',
  'unit_cap',
  'gpa_minimum',
  'pending_review',
]

/** The planner's interactions on a course node. */
export type CourseAction = 'mark_completed' | 'reverse_completion'
export const COURSE_ACTION_VALUES: readonly CourseAction[] = [
  'mark_completed',
  'reverse_completion',
]

/** A course attempt record (planner records are always self-reported). */
export interface CourseAttemptModel {
  readonly course_attempt_id: number
  readonly course_id: number | null
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly reported_code: string
  readonly context_catalog_edition_id: number | null
  readonly term: TermModel | null
  readonly outcome: AttemptOutcome
  readonly grade: Grade | null
  readonly units_x100: number | null
  readonly verification_status: VerificationStatus
  readonly source: EvidenceSourceModel
  readonly created_at: string
  readonly retraction: RetractionModel | null
}

/** A source-stated designation of a course version (e.g. a GE area code). */
export interface CourseAttributeModel {
  readonly code: string
  readonly provenance_id: number
}

/** Whether a completed course counts toward the plan (green/orange basis). */
export interface CourseAuditModel {
  readonly course_id: number
  readonly course_code: string | null
  readonly applicability: Applicability
  readonly reason: AuditReason
  readonly message: string
  readonly credit: CreditRefModel
  readonly other_credits: readonly CreditRefModel[]
  readonly uses: readonly RequirementUseModel[]
  readonly possible: readonly RequirementUseModel[]
  readonly scopes: readonly RequirementScope[]
  readonly self_reported: boolean
}

/** An official course a reference may mean. */
export interface CourseCandidateModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly titles: readonly string[]
  readonly on_roadmap: boolean
  readonly status: DisplayStatus | null
}

export interface CourseCatalogDetailModel {
  readonly course: CourseModel
  readonly catalog_edition: CatalogEditionModel
  readonly version: CourseVersionModel
  readonly requisites: RequisiteSummaryModel
  readonly citations: ValuesOf_CitationModel_
}

export interface CourseCommandBatchCancelRequest {
  /** The one-time token from the preview's confirmation. */
  readonly token: string
  readonly source?: CommandSource
}

/** Confirm every ready change of a previewed request; only the student confirms. */
export interface CourseCommandBatchConfirmRequest {
  /** The one-time token from the preview's confirmation. */
  readonly token: string
  /**
   * Chosen by the client, new for each confirmation it sends; sending the same confirmation again
   * with the same key replays its outcome.
   */
  readonly idempotency_key: string
  /**
   * The student's progress version the request was made from; any change since then is refused as
   * stale.
   */
  readonly expected_progress_version: number
  readonly consent?: readonly number[]
  readonly source?: CommandSource
}

/** A confirmed multi-course request applied in one transaction (or replayed). */
export interface CourseCommandBatchOutcomeResponse {
  readonly student_id: number
  readonly source: CommandSource
  readonly proposal_ids: readonly number[]
  readonly items: readonly BatchOutcomeItemModel[]
  readonly replayed: boolean
  readonly status_changes: readonly StatusChangeModel[]
  readonly progress_version: number
  readonly snapshot: AuditRunSummaryModel | null
  readonly progress: PlanProgressModel
  readonly roadmap: RoadmapGraphModel
  readonly courses: readonly CourseStateModel[]
}

/**
 * Several courses previewed as one request (a chat message naming them).
 *
 * Each course is decided exactly as its node would decide it; grades,
 * terms, and placement codes are never taken from chat.
 */
export interface CourseCommandBatchPreviewRequest {
  readonly items: readonly BatchCommandRequest[]
  readonly source?: CommandSource
  readonly expected_progress_version?: number | null
}

/** Several courses resolved, decided, and evaluated; nothing academic is written. */
export interface CourseCommandBatchPreviewResponse {
  readonly student_id: number
  readonly source: CommandSource
  readonly proposed_by: ProposedBy
  readonly progress_version: number
  readonly plan: DegreePlanSpecModel
  readonly items: readonly BatchItemModel[]
  readonly status_changes: readonly StatusChangeModel[]
  readonly confirmation: BatchConfirmationModel | null
  readonly can_confirm: boolean
  readonly requires_consent: boolean
}

export interface CourseCommandCancelRequest {
  /** The one-time token from the preview's confirmation. */
  readonly token: string
  readonly source?: CommandSource
}

/** Confirm a previewed change; only the student confirms. */
export interface CourseCommandConfirmRequest {
  /** The one-time token from the preview's confirmation. */
  readonly token: string
  /**
   * Chosen by the client, new for each confirmation it sends; sending the same confirmation again
   * with the same key replays its outcome.
   */
  readonly idempotency_key: string
  /**
   * The student's progress version the request was made from; any change since then is refused as
   * stale.
   */
  readonly expected_progress_version: number
  readonly consent?: readonly number[]
  readonly source?: CommandSource
}

/** A confirmed change applied in one transaction (or replayed). */
export interface CourseCommandOutcomeResponse {
  readonly student_id: number
  readonly source: CommandSource
  readonly operation: CourseOperation
  readonly claim: ClaimType
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly proposal_id: number
  readonly action_request_ids: readonly number[]
  readonly replayed: boolean
  readonly recorded: readonly CourseAttemptModel[]
  readonly retracted: readonly CourseAttemptModel[]
  readonly starting_course: StartingCourseModel | null
  readonly eligibility_evidence: EligibilityEvidenceModel | null
  readonly status_changes: readonly StatusChangeModel[]
  readonly progress_version: number
  readonly snapshot: AuditRunSummaryModel | null
  readonly progress: PlanProgressModel
  readonly roadmap: RoadmapGraphModel
  readonly courses: readonly CourseStateModel[]
}

/** One requested change on one course (``source`` labels the records). */
export interface CourseCommandPreviewRequest {
  readonly operation: CourseOperation
  readonly course: CourseReferenceModel
  readonly grade?: Grade | null
  readonly term?: TermModel | null
  readonly evidence_kind?: EligibilityEvidenceKind | null
  readonly placement_code?: string | null
  readonly source?: CommandSource
  readonly expected_progress_version?: number | null
}

/** A command resolved, decided, and evaluated; nothing academic is written. */
export interface CourseCommandPreviewResponse {
  readonly student_id: number
  readonly source: CommandSource
  readonly proposed_by: ProposedBy
  readonly command: CommandEchoModel
  readonly progress_version: number
  readonly plan: DegreePlanSpecModel
  readonly resolution: CourseResolutionModel
  readonly decision: CommandDecisionModel | null
  readonly status_changes: readonly StatusChangeModel[]
  readonly confirmation: ConfirmationModel | null
  readonly can_confirm: boolean
  readonly requires_consent: boolean
}

/** The records completing a course and what they rest on. */
export interface CourseCompletionModel {
  readonly course_id: number
  readonly records: readonly CompletionRecordModel[]
  readonly basis: CompletionBasis
  readonly label: string
  readonly is_planner_claim: boolean
  readonly reversible: boolean
}

export interface CourseDetailResponse {
  readonly student_id: number
  readonly progress_version: number
  readonly plan: DegreePlanSpecModel
  readonly course: CourseStateDetailModel
  readonly mark_completed: TransitionDecisionModel
  readonly reverse_completion: TransitionDecisionModel
}

export interface CourseListResponse {
  readonly catalog_edition_id: number
  readonly courses: readonly CourseSummaryModel[]
}

/** A course as the message names it (a normalized code, or a title). */
export interface CourseMentionModel {
  readonly code: string | null
  readonly title: string | null
}

/** A course's identity, stable across catalog editions. */
export interface CourseModel {
  readonly course_id: number
  readonly university_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly code: string
}

/** One course of the combined graph, with its links, pathways, and status. */
export interface CourseNodeModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly title: string | null
  readonly min_units_x100: number | null
  readonly max_units_x100: number | null
  readonly course_version_id: number | null
  readonly catalog_edition_id: number | null
  readonly provenance_id: number | null
  readonly links: readonly RequirementLinkModel[]
  readonly pathways: readonly RequirementScope[]
  readonly supports: readonly RequirementScope[]
  readonly completed: boolean
  readonly self_reported: boolean
  readonly in_progress: boolean
  readonly applicability: Applicability | null
  readonly eligibility: EligibilityStatus | null
  readonly requisite_rule_id: number | null
  readonly status: DisplayStatus
  readonly label: string
  readonly color: StatusColor
  readonly reason_code: string
  readonly message: string
  readonly shared: boolean
  readonly outstanding: boolean
  readonly eligibility_result: EligibilityResultModel | null
}

/** What a command asks to change on a course. */
export type CourseOperation =
  | 'mark_completed'
  | 'reverse_completion'
  | 'record_planned'
  | 'attach_placement_evidence'
export const COURSE_OPERATION_VALUES: readonly CourseOperation[] = [
  'mark_completed',
  'reverse_completion',
  'record_planned',
  'attach_placement_evidence',
]

/**
 * How a command names its course; resolved only against published data.
 *
 * A roadmap node sends ``course_id``; chat may send a ``code`` (loose
 * spellings such as ``csc15`` are accepted) and/or a ``title``. When
 * several are given they must name the same course.
 */
export interface CourseReferenceModel {
  readonly course_id?: number | null
  readonly code?: string | null
  readonly title?: string | null
}

/** A required course of the same catalog edition. */
export interface CourseRequisiteModel {
  /** Always 'course' (course leaves have no stored kind). */
  readonly kind?: 'course'
  readonly node_id: number
  readonly position: number
  readonly course_version_id: number
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly timing: RequisiteTiming
  readonly min_grade: Grade | null
}

/** The official course a reference names, or what to ask the student. */
export interface CourseResolutionModel {
  readonly status: ResolutionStatus
  readonly message: string
  readonly course: CourseCandidateModel | null
  readonly matched_by: readonly MatchedBy[]
  readonly candidates: readonly CourseCandidateModel[]
  readonly resolved: boolean
}

export interface CourseStateDetailModel {
  readonly course_id: number
  readonly status: DisplayStatus
  readonly label: string
  readonly color: StatusColor
  readonly completion: CourseCompletionModel | null
  readonly mark_completed: ActionAvailabilityModel
  readonly reverse_completion: ActionAvailabilityModel
  readonly node: CourseNodeModel
}

/** A roadmap course's status and the interactions it offers. */
export interface CourseStateModel {
  readonly course_id: number
  readonly status: DisplayStatus
  readonly label: string
  readonly color: StatusColor
  readonly completion: CourseCompletionModel | null
  readonly mark_completed: ActionAvailabilityModel
  readonly reverse_completion: ActionAvailabilityModel
}

export interface CourseSummaryModel {
  readonly version: CourseVersionModel
  readonly requisite_state: RequisiteState
}

/** A course as described by one catalog edition. */
export interface CourseVersionModel {
  readonly course_version_id: number
  readonly catalog_edition_id: number
  readonly course_id: number
  readonly university_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly code: string
  readonly title: string
  readonly min_units_x100: number
  readonly max_units_x100: number
  readonly division: Division | null
  readonly description: string | null
  readonly provenance_id: number
  readonly attributes: readonly CourseAttributeModel[]
}

export interface CourseworkEntryModel {
  readonly ref: EvidenceRefModel
  readonly course_id: number | null
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly outcome: AttemptOutcome
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly units_x100: number | null
  readonly verification: VerificationModel | null
  readonly verification_status: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly context_catalog_edition_id: number | null
  readonly recorded_at: string
  readonly classification: EvidenceClassification
  readonly pending_resolution: boolean
}

/** A new local profile. It holds no legal name, email, or student number. */
export interface CreateStudentRequest {
  readonly display_name?: string | null
}

export interface CreditAuditModel {
  readonly credit: CreditRefModel
  readonly course_id: number | null
  readonly course_code: string | null
  readonly standing: CreditStanding
  readonly role: CreditRole
  readonly applicability: Applicability
  readonly reason: AuditReason
  readonly message: string
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly verification: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly is_self_reported: boolean
}

/** Which table an earned credit comes from. */
export type CreditKind = 'course_attempt' | 'external_credit'
export const CREDIT_KIND_VALUES: readonly CreditKind[] = [
  'course_attempt',
  'external_credit',
]

/** One earned-credit record: a course attempt or an external credit. */
export interface CreditRefModel {
  readonly kind: CreditKind
  readonly record_id: number
}

/** What a credit record is in its course's result. */
export type CreditRole = 'course_credit' | 'repeat' | 'duplicate' | 'unmatched'
export const CREDIT_ROLE_VALUES: readonly CreditRole[] = [
  'course_credit',
  'repeat',
  'duplicate',
  'unmatched',
]

/** Whether a credit identifies a course here well enough to count. */
export type CreditStanding = 'usable' | 'equivalence_not_verified' | 'no_equivalent' | 'unresolved_course'
export const CREDIT_STANDING_VALUES: readonly CreditStanding[] = [
  'usable',
  'equivalence_not_verified',
  'no_equivalent',
  'unresolved_course',
]

/** Units of transfer or exam credit (x100) in the source's unit system. */
export interface CreditUnitsModel {
  readonly units_x100: number
  readonly system: UnitSystem
}

export interface DatabaseReadiness {
  readonly status: 'ready' | FailureKind
  readonly message: string
  readonly retryable: boolean | null
}

export interface DegreeAuditModel {
  readonly engine_version: string
  readonly student_id: number
  readonly university_id: number
  readonly progress_version: number
  readonly plan: DegreePlanSpecModel
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly rules_complete: boolean
  readonly sources: readonly SourceAuditModel[]
  readonly courses: readonly CourseAuditModel[]
  readonly credits: readonly CreditAuditModel[]
  readonly issues: readonly AuditIssueModel[]
  readonly totals: AuditTotalsModel
}

/** A plan: catalog year plus a major and an optional minor (by edition id). */
export interface DegreePlanSpecModel {
  readonly catalog_edition_id: number
  readonly major_program_edition_id: number | null
  readonly minor_program_edition_id: number | null
}

/** A problem in the catalog data handed to the engine (student-independent). */
export type DiagnosticCode =
  | 'requisite_cycle'
  | 'corequisite_group'
  | 'self_reference'
  | 'dangling_reference'
  | 'reference_mismatch'
  | 'out_of_scope_reference'
  | 'out_of_scope_course'
  | 'out_of_scope_rule'
  | 'rule_key_mismatch'
  | 'rule_without_course'
  | 'incomplete_expression'
  | 'inconsistent_structure'
  | 'malformed_node'
  | 'expression_too_deep'
export const DIAGNOSTIC_CODE_VALUES: readonly DiagnosticCode[] = [
  'requisite_cycle',
  'corequisite_group',
  'self_reference',
  'dangling_reference',
  'reference_mismatch',
  'out_of_scope_reference',
  'out_of_scope_course',
  'out_of_scope_rule',
  'rule_key_mismatch',
  'rule_without_course',
  'incomplete_expression',
  'inconsistent_structure',
  'malformed_node',
  'expression_too_deep',
]

export type DiagnosticSeverity = 'needs_review' | 'note'
export const DIAGNOSTIC_SEVERITY_VALUES: readonly DiagnosticSeverity[] = [
  'needs_review',
  'note',
]

/** What a course node shows (stable snake_case codes). */
export type DisplayStatus = 'counts' | 'not_applicable' | 'available' | 'locked' | 'needs_review'
export const DISPLAY_STATUS_VALUES: readonly DisplayStatus[] = [
  'counts',
  'not_applicable',
  'available',
  'locked',
  'needs_review',
]

/** Course level as stated by a catalog source. */
export type Division = 'lower' | 'upper' | 'graduate'
export const DIVISION_VALUES: readonly Division[] = [
  'lower',
  'upper',
  'graduate',
]

export interface DoubleUseCheckModel {
  readonly counterpart_scope: RequirementScope
  readonly minor_set_id: number
  readonly counterpart_set_id: number
  readonly decision: SharingDecisionModel
}

/** Whether a verified policy says if minor credit may also count elsewhere. */
export type DoubleUseStatus = 'verified' | 'needs_review'
export const DOUBLE_USE_STATUS_VALUES: readonly DoubleUseStatus[] = [
  'verified',
  'needs_review',
]

export type EligibilityEvidenceKind = 'placement' | 'prerequisite_waiver' | 'enrollment_permission'
export const ELIGIBILITY_EVIDENCE_KIND_VALUES: readonly EligibilityEvidenceKind[] = [
  'placement',
  'prerequisite_waiver',
  'enrollment_permission',
]

/** Placement, waiver, or permission evidence: never credit. */
export interface EligibilityEvidenceModel {
  readonly eligibility_evidence_id: number
  readonly kind: EligibilityEvidenceKind
  readonly course_id: number | null
  readonly placement_code: string | null
  readonly description: string
  readonly term: TermModel | null
  readonly context_catalog_edition_id: number | null
  readonly verification_status: VerificationStatus
  readonly source: EvidenceSourceModel
  readonly created_at: string
  readonly retraction: RetractionModel | null
}

/**
 * Whether a course may be taken, why, and what is missing.
 *
 * Never depends on the selected programs and never says what counts toward
 * a degree.
 */
export interface EligibilityResultModel {
  readonly course_version_id: number
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly catalog_edition_id: number
  readonly status: EligibilityStatus
  readonly reason: ReasonCode
  readonly message: string
  readonly policy: EvidencePolicy
  readonly requisite_rule_id: number | null
  readonly rule_structure: RequisiteStructure | null
  readonly rule_review_status: ReviewStatus | null
  readonly rule_source_text: string | null
  readonly provenance_id: number | null
  readonly tree: NodeResultModel | null
  readonly missing: readonly NodeResultModel[]
  readonly co_enrollment: readonly NodeResultModel[]
  readonly co_enrollment_versions: readonly number[]
  readonly evidence_used: readonly EvidenceUseModel[]
  readonly notes: readonly EvidenceUseModel[]
  readonly diagnostics: readonly CatalogDiagnosticModel[]
  readonly relies_on_self_reported: boolean
  readonly bases: readonly SatisfactionBasis[]
}

/** Whether a student may take a course, as far as its requisites go. */
export type EligibilityStatus = 'eligible' | 'blocked' | 'unknown'
export const ELIGIBILITY_STATUS_VALUES: readonly EligibilityStatus[] = [
  'eligible',
  'blocked',
  'unknown',
]

export interface EquivalenceClaimModel {
  /** A course code such as 'CSC 20' (loose spellings like 'csc20'). */
  readonly course_code: string
  readonly status?: EquivalenceStatus
}

/** ``claimed`` by the student, or ``verified`` from documentation. */
export type EquivalenceStatus = 'claimed' | 'verified'
export const EQUIVALENCE_STATUS_VALUES: readonly EquivalenceStatus[] = [
  'claimed',
  'verified',
]

/** Every error response of the API (absent context fields are omitted). */
export interface ErrorResponse {
  readonly status: number
  readonly code: string
  readonly detail: string
  readonly field?: string | null
  readonly errors?: readonly FieldErrorModel[] | null
  readonly entity?: string | null
  readonly existing_id?: number | null
  readonly expected_progress_version?: number | null
  readonly current_progress_version?: number | null
  readonly missing_questions?: readonly string[] | null
  readonly required_consent?: readonly number[] | null
  readonly rejection_code?: string | null
  readonly plan_issues?: readonly PlanIssueModel[] | null
  readonly decision?: CommandDecisionModel | null
  readonly status_changes?: readonly StatusChangeModel[] | null
  readonly retryable?: boolean | null
}

export interface EvidenceCitationModel {
  readonly university_key: string
  readonly source_key: string
  readonly source_kind: string
  readonly program_kind: string | null
  readonly program_key: string | null
  readonly subject_code: string | null
  readonly page_heading: string
  /** The official page the text was retrieved from. */
  readonly url: string
  readonly retrieval_id: number
  readonly retrieved_at: string
  readonly document_sha256: string
  /** The catalog edition exactly as the page states it. */
  readonly stated_catalog_edition: string
  /** The edition's years, YYYY-YYYY. */
  readonly catalog_edition: string
  readonly heading_path: readonly string[]
  /** Element path and position in the page. */
  readonly locator: string
  /** Exact substring of the passage text. */
  readonly quote: string
  readonly quote_start: number
  readonly quote_end: number
}

/** What one item of a student's starting point or history asserts. */
export type EvidenceClassification =
  | 'planned'
  | 'self_reported_completed'
  | 'institution_verified_completed'
  | 'attempt_not_completed'
  | 'transfer_or_exam_credit'
  | 'placement_or_permission'
  | 'experience_only'
export const EVIDENCE_CLASSIFICATION_VALUES: readonly EvidenceClassification[] = [
  'planned',
  'self_reported_completed',
  'institution_verified_completed',
  'attempt_not_completed',
  'transfer_or_exam_credit',
  'placement_or_permission',
  'experience_only',
]

/** What one evidence item did for one requirement. */
export type EvidenceEffect = 'satisfies' | 'undetermined' | 'does_not_satisfy' | 'not_applied'
export const EVIDENCE_EFFECT_VALUES: readonly EvidenceEffect[] = [
  'satisfies',
  'undetermined',
  'does_not_satisfy',
  'not_applied',
]

export interface EvidenceHitModel {
  readonly rank: number
  /** Stable chunk id of the passage. */
  readonly passage_key: string
  readonly text: string
  readonly role: ScopeRole
  readonly citation: EvidenceCitationModel
  readonly matched_terms: readonly string[]
  readonly lexical_score: number | null
  readonly similarity: number | null
}

export type EvidenceKind =
  | 'course_attempt'
  | 'external_credit'
  | 'eligibility_evidence'
  | 'starting_course'
  | 'experience'
export const EVIDENCE_KIND_VALUES: readonly EvidenceKind[] = [
  'course_attempt',
  'external_credit',
  'eligibility_evidence',
  'starting_course',
  'experience',
]

/** The channel through which evidence was entered. */
export type EvidenceOrigin = 'onboarding' | 'profile_form' | 'roadmap' | 'chat'
export const EVIDENCE_ORIGIN_VALUES: readonly EvidenceOrigin[] = [
  'onboarding',
  'profile_form',
  'roadmap',
  'chat',
]

/**
 * Which institutional coursework records may meet a requirement.
 *
 * Self-reported completions (including every completion marked on the
 * roadmap or in chat) count by default, as the planner's semantics state,
 * and every use is labeled self-reported. ``verified_only`` treats them as
 * undetermined until verified. Placement, permission, and equivalences of
 * outside credit must be verified under either policy.
 */
export type EvidencePolicy = 'self_reported_and_verified' | 'verified_only'
export const EVIDENCE_POLICY_VALUES: readonly EvidencePolicy[] = [
  'self_reported_and_verified',
  'verified_only',
]

/** The kinds of history records that can be retracted or replaced. */
export type EvidenceRecordKind = 'course_attempt' | 'external_credit' | 'eligibility_evidence' | 'experience'
export const EVIDENCE_RECORD_KIND_VALUES: readonly EvidenceRecordKind[] = [
  'course_attempt',
  'external_credit',
  'eligibility_evidence',
  'experience',
]

/** Identifies one history record of the student. */
export interface EvidenceRefModel {
  readonly kind: EvidenceRecordKind
  readonly record_id: number
}

/** Cited passages of archived official catalog pages, or why there are none. */
export interface EvidenceResponse {
  readonly status: EvidenceStatus
  readonly question: string
  readonly mode: RetrievalMode
  readonly fallback_reason: FallbackReason | null
  readonly terms: readonly string[]
  readonly topics: readonly EvidenceTopic[]
  readonly scope: EvidenceScopeModel | null
  readonly hits: readonly EvidenceHitModel[]
  readonly exclusions: readonly ExclusionModel[]
  readonly notices: readonly NoticeModel[]
  readonly unanswered: string | null
}

export interface EvidenceResultModel {
  readonly snapshot: OnboardingSnapshotModel
  readonly recorded: EvidenceRefModel | null
  readonly retracted: EvidenceRefModel | null
}

export interface EvidenceScopeModel {
  readonly university_key: string
  readonly catalog_edition: string
  readonly pages: readonly ScopePageModel[]
}

export interface EvidenceSourceModel {
  readonly origin: EvidenceOrigin
  readonly action_request_id: number | null
}

export type EvidenceStatus =
  | 'found'
  | 'no_match'
  | 'index_empty'
  | 'edition_not_indexed'
  | 'unsupported_query'
  | 'scope_unavailable'
  | 'index_unavailable'
export const EVIDENCE_STATUS_VALUES: readonly EvidenceStatus[] = [
  'found',
  'no_match',
  'index_empty',
  'edition_not_indexed',
  'unsupported_query',
  'scope_unavailable',
  'index_unavailable',
]

/** Question topics that carry a fixed caution. */
export type EvidenceTopic = 'transfer_credit' | 'placement' | 'double_counting' | 'course_sequence'
export const EVIDENCE_TOPIC_VALUES: readonly EvidenceTopic[] = [
  'transfer_credit',
  'placement',
  'double_counting',
  'course_sequence',
]

/** How one of the student's records was considered for one requirement. */
export interface EvidenceUseModel {
  readonly kind: EvidenceKind
  readonly record_id: number | null
  readonly course_id: number | null
  readonly verification: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly effect: EvidenceEffect
  readonly reason: ReasonCode
  readonly basis: SatisfactionBasis | null
  readonly message: string
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly is_self_reported: boolean
}

export interface ExclusionModel {
  readonly passage_key: string
  readonly reason: ExclusionReason
}

/** Why a matching passage was withheld. */
export type ExclusionReason = 'corrupted_passage' | 'superseded_source' | 'outdated_index' | 'out_of_scope'
export const EXCLUSION_REASON_VALUES: readonly ExclusionReason[] = [
  'corrupted_passage',
  'superseded_source',
  'outdated_index',
  'out_of_scope',
]

/** Experience without academic credit. */
export interface ExperienceEntryModel {
  readonly ref: EvidenceRefModel
  readonly description: string
  readonly subject: string | null
  readonly related_course_id: number | null
  readonly related_course_code: string | null
  readonly verification_status: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly recorded_at: string
  readonly classification: EvidenceClassification
}

export interface ExplanationModel {
  readonly question: string
  readonly topic: AdvisorTopic
  /** Course codes the question is about. */
  readonly subjects: readonly string[]
  readonly target_program: string | null
  /** A short answer made only of verified facts. */
  readonly answer: string
  readonly facts: readonly AdvisorFactModel[]
  readonly open_questions: readonly OpenQuestionModel[]
  readonly sources: readonly ExplanationSourceModel[]
  readonly retrieval: RetrievalSummaryModel | null
  readonly notices: readonly NoticeModel[]
  readonly narrative: readonly StatementModel[]
  readonly narrative_status: NarrativeStatus
  readonly narrative_message: string
  readonly narrative_problem: string
  readonly model: string | null
  readonly progress_version: number | null
}

export interface ExplanationSourceModel {
  /** S1, S2, ...: a retrieved catalog passage. */
  readonly key: string
  readonly passage_key: string
  readonly role: ScopeRole
  readonly text: string
  readonly citation: EvidenceCitationModel
}

export interface ExternalCreditEntryModel {
  readonly ref: EvidenceRefModel
  readonly kind: ExternalCreditKind
  readonly source_institution_name: string | null
  readonly source_course_code: string | null
  readonly source_course_title: string | null
  readonly exam_name: string | null
  readonly exam_score: string | null
  readonly term: TermModel | null
  readonly units: CreditUnitsModel | null
  readonly grade: Grade | null
  readonly equivalent_course_id: number | null
  readonly equivalent_course_code: string | null
  readonly equivalence_status: EquivalenceStatus | null
  readonly verification: VerificationModel | null
  readonly verification_status: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly recorded_at: string
  readonly classification: EvidenceClassification
}

export type ExternalCreditKind = 'transfer_course' | 'ap_exam' | 'ib_exam' | 'clep_exam' | 'other_exam'
export const EXTERNAL_CREDIT_KIND_VALUES: readonly ExternalCreditKind[] = [
  'transfer_course',
  'ap_exam',
  'ib_exam',
  'clep_exam',
  'other_exam',
]

export interface FactCitationModel {
  readonly source_citation_id: number
  /** The official page the statement comes from. */
  readonly url: string
  readonly stated_catalog_edition: string | null
  /** The official text the citation quotes. */
  readonly excerpt: string
}

export type FactKind =
  | 'plan'
  | 'course_status'
  | 'prerequisite'
  | 'completion'
  | 'requirement'
  | 'plan_change'
  | 'minor'
  | 'progress'
export const FACT_KIND_VALUES: readonly FactKind[] = [
  'plan',
  'course_status',
  'prerequisite',
  'completion',
  'requirement',
  'plan_change',
  'minor',
  'progress',
]

/** Why the database could not serve a request (stable codes). */
export type FailureKind =
  | 'database_not_found'
  | 'database_schema_not_current'
  | 'database_unsupported'
  | 'database_unavailable'
  | 'stored_data_invalid'
  | 'database_usage_error'
export const FAILURE_KIND_VALUES: readonly FailureKind[] = [
  'database_not_found',
  'database_schema_not_current',
  'database_unsupported',
  'database_unavailable',
  'stored_data_invalid',
  'database_usage_error',
]

/** Why a search used the lexical baseline instead of hybrid retrieval. */
export type FallbackReason =
  | 'embeddings_off'
  | 'no_embeddings'
  | 'embedding_model_changed'
  | 'ollama_unavailable'
  | 'embedding_model_missing'
  | 'ollama_timeout'
  | 'invalid_embedding_response'
  | 'embedding_dimension_mismatch'
  | 'too_many_vectors'
export const FALLBACK_REASON_VALUES: readonly FallbackReason[] = [
  'embeddings_off',
  'no_embeddings',
  'embedding_model_changed',
  'ollama_unavailable',
  'embedding_model_missing',
  'ollama_timeout',
  'invalid_embedding_response',
  'embedding_dimension_mismatch',
  'too_many_vectors',
]

/** One violation of the request schema. */
export interface FieldErrorModel {
  readonly location: readonly (string | number)[]
  readonly message: string
  readonly type: string
}

/** Grade symbols as recorded on coursework (codes, not interpretations). */
export type Grade =
  | 'A'
  | 'A-'
  | 'B+'
  | 'B'
  | 'B-'
  | 'C+'
  | 'C'
  | 'C-'
  | 'D+'
  | 'D'
  | 'D-'
  | 'F'
  | 'CR'
  | 'NC'
  | 'P'
  | 'NP'
  | 'W'
  | 'WU'
  | 'I'
  | 'IC'
export const GRADE_VALUES: readonly Grade[] = [
  'A',
  'A-',
  'B+',
  'B',
  'B-',
  'C+',
  'C',
  'C-',
  'D+',
  'D',
  'D-',
  'F',
  'CR',
  'NC',
  'P',
  'NP',
  'W',
  'WU',
  'I',
  'IC',
]

export type HTTPValidationError = {
  readonly detail?: readonly ValidationError[]
} & Readonly<Record<string, unknown>>

/**
 * Liveness report for the API process.
 *
 * A healthy response only means the API process is serving requests. It does
 * not imply that any catalog edition, program, or requirement has been
 * published.
 */
export interface HealthResponse {
  readonly status: 'ok'
  readonly service: string
  readonly version: string
  readonly api_version: string
}

/** Chat requests the advisor can turn into an uncommitted proposal. */
export type IntentKind =
  | 'mark_completed'
  | 'record_planned'
  | 'record_placement'
  | 'record_experience'
  | 'report_credit'
  | 'add_minor'
  | 'change_minor'
  | 'remove_minor'
export const INTENT_KIND_VALUES: readonly IntentKind[] = [
  'mark_completed',
  'record_planned',
  'record_placement',
  'record_experience',
  'report_credit',
  'add_minor',
  'change_minor',
  'remove_minor',
]

export interface IntentModel {
  readonly kind: IntentKind
  readonly interpreted_by: Interpreter
  readonly course_code: string | null
  readonly course_title: string | null
  readonly courses: readonly CourseMentionModel[]
  readonly minor: string | null
  readonly experience: string | null
}

/** Who read the message as a request, and why the other reader was not used. */
export interface InterpretationModel {
  readonly reader: Interpreter | null
  readonly model: ModelReading
  readonly note: string | null
  readonly rejected_because: string
}

/** Who read the request: fixed phrase rules, or the local model. */
export type Interpreter = 'rules' | 'model'
export const INTERPRETER_VALUES: readonly Interpreter[] = [
  'rules',
  'model',
]

/** Catalog or plan gaps that kept something from being decided. */
export type IssueCode =
  | 'rules_missing'
  | 'rules_pending_review'
  | 'rule_unstructured'
  | 'rule_malformed'
  | 'constraint_pending_review'
  | 'gpa_not_evaluated'
  | 'sharing_undetermined'
  | 'general_electives_unconfirmed'
  | 'major_not_selected'
  | 'out_of_scope_data'
export const ISSUE_CODE_VALUES: readonly IssueCode[] = [
  'rules_missing',
  'rules_pending_review',
  'rule_unstructured',
  'rule_malformed',
  'constraint_pending_review',
  'gpa_not_evaluated',
  'sharing_undetermined',
  'general_electives_unconfirmed',
  'major_not_selected',
  'out_of_scope_data',
]

/** Which part of a reference named the resolved course. */
export type MatchedBy = 'course_id' | 'code' | 'title'
export const MATCHED_BY_VALUES: readonly MatchedBy[] = [
  'course_id',
  'code',
  'title',
]

export type MembersOf_AnswerKind_ = readonly AnswerKind[]

export interface MinorOptionListResponse {
  readonly student_id: number
  readonly minors: readonly MinorOptionModel[]
}

/** A minor of the student's catalog year and how it would combine. */
export interface MinorOptionModel {
  readonly program_edition: ProgramEditionModel
  readonly catalog_edition: CatalogEditionModel
  readonly support: MinorSupportModel
  readonly selected: boolean
  readonly check: PlanCheckModel
  readonly selectable: boolean
}

/**
 * What a catalog edition supports for one minor (the publication contract).
 *
 * Not a column: derived from stored rules by :func:`minor_support`.
 */
export type MinorSupport = 'supported' | 'pending_review' | 'unavailable'
export const MINOR_SUPPORT_VALUES: readonly MinorSupport[] = [
  'supported',
  'pending_review',
  'unavailable',
]

/** A minor's publication contract in its catalog edition. */
export interface MinorSupportModel {
  readonly support: MinorSupport
  readonly availability: RequirementsAvailability
  readonly major_double_use: DoubleUseStatus
  readonly sharing_policy_ids: readonly number[]
  readonly guidance: readonly string[]
  readonly selectable: boolean
  readonly definitive_audit: boolean
}

export interface ModelCheckModel {
  /** The configured Ollama model name. */
  readonly name: string
  readonly state: ModelState
  /** The command that installs it (never run by the application). */
  readonly pull_command: string
}

/** What became of the local model's reading of a statement. */
export type ModelReading =
  | 'used'
  | 'not_asked'
  | 'no_request'
  | 'unavailable'
  | 'timeout'
  | 'model_missing'
  | 'model_loading'
  | 'service_error'
  | 'malformed_output'
  | 'rejected_output'
export const MODEL_READING_VALUES: readonly ModelReading[] = [
  'used',
  'not_asked',
  'no_request',
  'unavailable',
  'timeout',
  'model_missing',
  'model_loading',
  'service_error',
  'malformed_output',
  'rejected_output',
]

export type ModelState = 'installed' | 'missing' | 'unknown' | 'off'
export const MODEL_STATE_VALUES: readonly ModelState[] = [
  'installed',
  'missing',
  'unknown',
  'off',
]

export interface MoveToStepRequest {
  readonly step: OnboardingStep
}

/** Whether the explanation includes the local model's checked wording. */
export type NarrativeStatus =
  | 'checked'
  | 'off'
  | 'skipped'
  | 'unavailable'
  | 'timeout'
  | 'model_missing'
  | 'model_loading'
  | 'service_error'
  | 'empty_output'
  | 'malformed_output'
  | 'invalid_citation'
  | 'uncited_statement'
  | 'ungrounded_claim'
  | 'contradicts_facts'
export const NARRATIVE_STATUS_VALUES: readonly NarrativeStatus[] = [
  'checked',
  'off',
  'skipped',
  'unavailable',
  'timeout',
  'model_missing',
  'model_loading',
  'service_error',
  'empty_output',
  'malformed_output',
  'invalid_citation',
  'uncited_statement',
  'ungrounded_claim',
  'contradicts_facts',
]

/** The value of one requisite node, with its children or evidence. */
export interface NodeResultModel {
  readonly node_id: number
  readonly kind: RequisiteNodeKind
  readonly outcome: Outcome
  readonly reason: ReasonCode
  readonly message: string
  readonly children: readonly NodeResultModel[]
  readonly course_id: number | null
  readonly course_version_id: number | null
  readonly course_code: string | null
  readonly timing: RequisiteTiming | null
  readonly min_grade: Grade | null
  readonly condition_text: string | null
  readonly condition_code: string | null
  readonly evidence: readonly EvidenceUseModel[]
}

export interface NoticeModel {
  readonly code: string
  readonly text: string
}

export type OllamaState =
  | 'reachable'
  | 'not_installed'
  | 'not_running'
  | 'timeout'
  | 'service_error'
  | 'invalid_response'
  | 'not_checked'
export const OLLAMA_STATE_VALUES: readonly OllamaState[] = [
  'reachable',
  'not_installed',
  'not_running',
  'timeout',
  'service_error',
  'invalid_response',
  'not_checked',
]

export type OnboardingPurpose = 'initial' | 'edit'
export const ONBOARDING_PURPOSE_VALUES: readonly OnboardingPurpose[] = [
  'initial',
  'edit',
]

export interface OnboardingQuestionModel {
  readonly key: string
  readonly step: OnboardingStep
  readonly required: boolean
  readonly allowed_answers: MembersOf_AnswerKind_
  readonly subject: string | null
}

export interface OnboardingSessionModel {
  readonly onboarding_session_id: number
  readonly purpose: OnboardingPurpose
  readonly status: OnboardingSessionStatus
  readonly current_step: string | null
  readonly started_at: string
  readonly ended_at: string | null
}

export type OnboardingSessionStatus = 'open' | 'completed' | 'abandoned'
export const ONBOARDING_SESSION_STATUS_VALUES: readonly OnboardingSessionStatus[] = [
  'open',
  'completed',
  'abandoned',
]

/** The onboarding state, every question, and the normalized profile. */
export interface OnboardingSnapshotModel {
  readonly student_id: number
  readonly state: OnboardingState
  readonly session: OnboardingSessionModel | null
  readonly questions: readonly QuestionStatusModel[]
  readonly profile: StudentAcademicProfileModel
  readonly missing_required: readonly OnboardingQuestionModel[]
  readonly can_complete: boolean
  readonly first_incomplete_step: OnboardingStep
  readonly roadmap_ready: boolean
}

/**
 * Where a student is in the onboarding lifecycle.
 *
 * ===============  ==========================================================
 * ``no_profile``   no student record exists (never created, or an unknown id)
 * ``not_started``  a profile exists but onboarding was never opened
 * ``draft``        initial onboarding is under way; answers are saved as
 *                  given, and a closed draft can be reopened
 * ``complete``     onboarding was completed; the roadmap may be personalized
 * ``editing``      completed, and an edit session is open (re-entry)
 * ===============  ==========================================================
 */
export type OnboardingState = 'no_profile' | 'not_started' | 'draft' | 'complete' | 'editing'
export const ONBOARDING_STATE_VALUES: readonly OnboardingState[] = [
  'no_profile',
  'not_started',
  'draft',
  'complete',
  'editing',
]

/**
 * Sections of the onboarding flow, in the order they are presented.
 *
 * The open session remembers the current step so a draft can be resumed
 * where the student left it.
 */
export type OnboardingStep =
  | 'catalog_year'
  | 'major'
  | 'minor'
  | 'starting_points'
  | 'academic_history'
  | 'review'
export const ONBOARDING_STEP_VALUES: readonly OnboardingStep[] = [
  'catalog_year',
  'major',
  'minor',
  'starting_points',
  'academic_history',
  'review',
]

export interface OpenQuestionModel {
  /** U1, U2, ... */
  readonly key: string
  readonly code: string
  readonly text: string
  readonly course_codes: readonly string[]
}

export interface OptionAuditModel {
  readonly requirement_option_id: number
  readonly position: number
  readonly kind: RequirementOptionKind
  readonly course_id: number | null
  readonly course_code: string | null
  readonly subject_code: string | null
  readonly division: Division | null
  readonly attribute_code: string | null
  readonly is_exclusion: boolean
  readonly state: OptionState
  readonly credits: readonly CreditRefModel[]
  readonly possible: readonly CreditRefModel[]
}

export type OptionState = 'met' | 'possible' | 'not_met' | 'exclusion'
export const OPTION_STATE_VALUES: readonly OptionState[] = [
  'met',
  'possible',
  'not_met',
  'exclusion',
]

/**
 * The value of one requisite node, from worst to best.
 *
 * ``all_of`` takes the worst value of its children and ``any_of`` the best
 * (Kleene logic extended by ``needs_co_enrollment``), so an unknown part
 * never turns an unmet requirement into a met one, and an empty group is
 * never vacuously true (the catalog check rejects it first).
 */
export type Outcome = 'unsatisfied' | 'unknown' | 'needs_co_enrollment' | 'satisfied'
export const OUTCOME_VALUES: readonly Outcome[] = [
  'unsatisfied',
  'unknown',
  'needs_co_enrollment',
  'satisfied',
]

export interface OverallProgressModel {
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly rules_complete: boolean
  readonly distinct_units: UnitProgressModel
  readonly requirement_uses: number
  readonly courses_counting: number
  readonly courses_not_counting: number
  readonly courses_undetermined: number
  readonly shared_courses: readonly number[]
  readonly double_counted_units_x100: number
}

export type OverlapCounterpartScope = 'major' | 'minor' | 'general_education' | 'graduation' | 'any'
export const OVERLAP_COUNTERPART_SCOPE_VALUES: readonly OverlapCounterpartScope[] = [
  'major',
  'minor',
  'general_education',
  'graduation',
  'any',
]

export type OverlapPermission = 'allowed' | 'prohibited' | 'limited'
export const OVERLAP_PERMISSION_VALUES: readonly OverlapPermission[] = [
  'allowed',
  'prohibited',
  'limited',
]

export type OverlapPolicyKind = 'course_sharing' | 'program_combination'
export const OVERLAP_POLICY_KIND_VALUES: readonly OverlapPolicyKind[] = [
  'course_sharing',
  'program_combination',
]

/** A published double-use or program-combination statement. */
export interface OverlapPolicyModel {
  readonly overlap_policy_id: number
  readonly catalog_edition_id: number
  readonly kind: OverlapPolicyKind
  readonly subject_set_id: number | null
  readonly subject_scope: RequirementScope
  readonly counterpart_scope: OverlapCounterpartScope
  readonly counterpart_program_id: number | null
  readonly permission: OverlapPermission
  readonly max_shared_units_x100: number | null
  readonly max_shared_courses: number | null
  readonly min_unshared_units_x100: number | null
  readonly review_status: ReviewStatus
  readonly source_text: string
  readonly provenance_id: number
}

/** The courses a filter emphasizes; nothing is removed from the graph. */
export interface PathwayViewModel {
  readonly filter: RoadmapFilter
  readonly members: readonly number[]
  readonly ancestors: readonly number[]
  readonly others: readonly number[]
  readonly edges: readonly string[]
}

/** Placement, prerequisite waiver, or enrollment permission: never credit. */
export interface PlacementEntryModel {
  readonly ref: EvidenceRefModel
  readonly kind: EligibilityEvidenceKind
  readonly course_id: number | null
  readonly course_code: string | null
  readonly placement_code: string | null
  readonly description: string
  readonly term: TermModel | null
  readonly verification: VerificationModel | null
  readonly verification_status: VerificationStatus
  readonly origin: EvidenceOrigin
  readonly recorded_at: string
  readonly classification: EvidenceClassification
}

export interface PlanAnswerResultModel {
  readonly snapshot: OnboardingSnapshotModel
  readonly change: PlanChangeModel | null
}

/**
 * Where a confirmed plan change comes from; it labels the change, never the rules.
 *
 * Both reach the same preview and apply pipeline. A change confirmed in
 * chat (only adding, changing, or removing the minor) was proposed by the
 * local assistant and is recorded with origin ``chat``, citing the
 * applied action request of the student's confirmation.
 */
export type PlanChangeChannel = 'plan_settings' | 'chat'
export const PLAN_CHANGE_CHANNEL_VALUES: readonly PlanChangeChannel[] = [
  'plan_settings',
  'chat',
]

/** Apply exactly the previewed change, once. */
export interface PlanChangeConfirmRequest {
  readonly change: ChangeMajorRequest | ChangeCatalogYearRequest | AddMinorRequest | ChangeMinorRequest | RemoveMinorRequest
  /**
   * The student's progress version the request was made from; any change since then is refused as
   * stale.
   */
  readonly expected_progress_version: number
  /**
   * Chosen by the client, new for each confirmation it sends; sending the same confirmation again
   * with the same key replays its outcome.
   */
  readonly idempotency_key: string
  readonly source?: PlanChangeChannel
}

export type PlanChangeKind = 'set_catalog_edition' | 'select_program' | 'remove_program'
export const PLAN_CHANGE_KIND_VALUES: readonly PlanChangeKind[] = [
  'set_catalog_edition',
  'select_program',
  'remove_program',
]

/** One entry of the append-only plan history. */
export interface PlanChangeModel {
  readonly plan_change_id: number
  readonly kind: PlanChangeKind
  readonly role: SelectionRole | null
  readonly previous_catalog_edition_id: number | null
  readonly new_catalog_edition_id: number | null
  readonly previous_program_edition_id: number | null
  readonly new_program_edition_id: number | null
  readonly source: PlanChangeSourceModel
  readonly changed_at: string
}

export type PlanChangeOrigin = 'onboarding' | 'plan_settings' | 'chat'
export const PLAN_CHANGE_ORIGIN_VALUES: readonly PlanChangeOrigin[] = [
  'onboarding',
  'plan_settings',
  'chat',
]

/** A confirmed plan change, applied in one transaction (or replayed). */
export interface PlanChangeOutcomeResponse {
  readonly student_id: number
  readonly change: PlanChangeModel | null
  readonly plan: DegreePlanSpecModel
  readonly snapshot: AuditRunSummaryModel | null
  readonly progress_version: number
  readonly preserved: RecordSummaryModel
  readonly combined: CombinedPlanModel
  readonly check: PlanCheckModel
  readonly progress: PlanProgressModel
  readonly roadmap: RoadmapGraphModel
  readonly replayed: boolean
}

export interface PlanChangePreviewRequest {
  readonly change: ChangeMajorRequest | ChangeCatalogYearRequest | AddMinorRequest | ChangeMinorRequest | RemoveMinorRequest
}

/** The effect of a plan change, computed without writing anything. */
export interface PlanChangePreviewResponse {
  readonly student_id: number
  readonly progress_version: number
  readonly change: ChangeMajorRequest | ChangeCatalogYearRequest | AddMinorRequest | ChangeMinorRequest | RemoveMinorRequest
  readonly current_plan: DegreePlanSpecModel
  readonly proposed_plan: DegreePlanSpecModel
  readonly changes_plan: boolean
  readonly can_apply: boolean
  readonly conflicts: readonly PlanIssueModel[]
  readonly unresolved: readonly PlanIssueModel[]
  readonly course_changes: readonly ApplicabilityChangeModel[]
  readonly preserved: RecordSummaryModel
  readonly notices: readonly string[]
  readonly current_combined: CombinedPlanModel
  readonly proposed_combined: CombinedPlanModel
  readonly current_check: PlanCheckModel
  readonly proposed_check: PlanCheckModel
  readonly current_progress: PlanProgressModel
  readonly proposed_progress: PlanProgressModel
  readonly requirements_added: readonly RequirementSummaryModel[]
  readonly requirements_removed: readonly RequirementSummaryModel[]
  readonly uncovered_requirements: readonly RequirementSummaryModel[]
  readonly shared_credits: readonly SharedCourseModel[]
}

export interface PlanChangeSourceModel {
  readonly origin: PlanChangeOrigin
  readonly action_request_id: number | null
}

export interface PlanCheckModel {
  readonly plan: DegreePlanSpecModel
  readonly major: ProgramEditionModel | null
  readonly minor: ProgramEditionModel | null
  readonly minor_support: MinorSupportModel | null
  readonly combination: CombinationDecisionModel | null
  readonly double_use: readonly DoubleUseCheckModel[]
  readonly issues: readonly PlanIssueModel[]
  readonly conflicts: readonly PlanIssueModel[]
  readonly unresolved: readonly PlanIssueModel[]
  readonly notes: readonly PlanIssueModel[]
  readonly can_apply: boolean
}

export interface PlanHistoryResponse {
  readonly changes: readonly PlanChangeModel[]
}

/** Stable codes of plan issues (snake_case, safe for API clients). */
export type PlanIssueCode =
  | 'major_required'
  | 'minor_unavailable'
  | 'minor_rules_pending_review'
  | 'combination_prohibited'
  | 'combination_undetermined'
  | 'combination_allowed'
  | 'double_use_undetermined'
  | 'double_use_prohibited'
  | 'double_use_limited'
  | 'double_use_allowed'
  | 'catalog_editions_differ'
export const PLAN_ISSUE_CODE_VALUES: readonly PlanIssueCode[] = [
  'major_required',
  'minor_unavailable',
  'minor_rules_pending_review',
  'combination_prohibited',
  'combination_undetermined',
  'combination_allowed',
  'double_use_undetermined',
  'double_use_prohibited',
  'double_use_limited',
  'double_use_allowed',
  'catalog_editions_differ',
]

/** A blocking conflict, a needs-review question, or a note about a plan. */
export interface PlanIssueModel {
  readonly code: PlanIssueCode
  readonly severity: CheckSeverity
  readonly message: string
  readonly scope: RequirementScope | null
  readonly program_edition_id: number | null
  readonly related_program_edition_id: number | null
  readonly policy_ids: readonly number[]
  readonly provenance_ids: readonly number[]
}

export interface PlanProgressModel {
  readonly plan: DegreePlanSpecModel
  readonly progress_version: number
  readonly major: ScopeProgressModel | null
  readonly minor: ScopeProgressModel | null
  readonly general_education: ScopeProgressModel
  readonly graduation: ScopeProgressModel
  readonly overall: OverallProgressModel
  readonly shared: readonly SharedCourseModel[]
}

/** The current plan, whether its combination is allowed, and progress. */
export interface PlanResponse {
  readonly student_id: number
  readonly progress_version: number
  readonly plan: CombinedPlanModel
  readonly check: PlanCheckModel
  readonly progress: PlanProgressModel
}

export interface PlanSummaryModel {
  readonly university_id: number
  readonly university_name: string
  readonly catalog_year: CatalogYearOptionModel | null
  readonly major: ProgramChoiceModel | null
  readonly minor: ProgramChoiceModel | null
}

/** One record a confirmed command writes. */
export interface PlannedChangeModel {
  readonly kind: ChangeKind
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly claim: ClaimType
  readonly requested: boolean
  readonly message: string
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly course_attempt_id: number | null
  readonly evidence_kind: EligibilityEvidenceKind | null
  readonly placement_code: string | null
  readonly replaces: string | null
}

export interface PlannedCompletionModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly catalog_edition_id: number | null
  readonly grade: Grade | null
  readonly term: TermModel | null
  readonly requested: boolean
}

export interface PlannedRetractionModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly course_attempt_id: number
  readonly origin: EvidenceOrigin
  readonly requested: boolean
}

export interface PrerequisiteCourseModel {
  readonly version: CourseVersionModel
  readonly requisite_state: RequisiteState
  readonly depth: number
}

/** ``source`` is named by the requisite rule of ``target``. */
export interface PrerequisiteEdgeModel {
  readonly source: number
  readonly target: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly source_code: string
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly target_code: string
  readonly timing: RequisiteTiming
  readonly min_grade: Grade | null
  readonly requisite_rule_id: number
  readonly rule_course_version_id: number
  readonly rule_review_status: ReviewStatus
  readonly provenance_id: number
  readonly node_id: number
  readonly groups: readonly RuleGroupModel[]
  readonly outcome: Outcome | null
  readonly in_cycle: boolean
  readonly alternative: boolean
  readonly same_term_allowed: boolean
  /** A stable id of the edge: its rule and leaf node. */
  readonly key: string
}

/** One course leaf of a published rule: ``course`` names ``required``. */
export interface PrerequisiteLinkModel {
  readonly course_id: number
  readonly course_version_id: number
  readonly requisite_rule_id: number
  readonly node_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly required_code: string
  readonly required_course_id: number | null
  readonly required_course_version_id: number
  readonly timing: RequisiteTiming
  readonly min_grade: Grade | null
  readonly groups: readonly RuleGroupStepModel[]
  readonly alternative: boolean
  readonly problem: DiagnosticCode | null
  readonly in_cycle: boolean
}

/** Every published rule that leads to a course (structure, not eligibility). */
export interface PrerequisiteMapModel {
  readonly catalog_edition_id: number
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly requisites: RequisiteSummaryModel
  readonly courses: readonly PrerequisiteCourseModel[]
  readonly links: readonly PrerequisiteLinkModel[]
  readonly diagnostics: readonly CatalogDiagnosticModel[]
}

/** Optional unverified note; ``null`` clears it. */
export interface PriorCourseworkNoteRequest {
  readonly note: string | null
}

/**
 * Things in a profile that need the student's (or a reviewer's) attention.
 *
 * None of them blocks onboarding; each is shown so nothing is silently
 * guessed.
 */
export type ProfileIssueCode =
  | 'unresolved_course_code'
  | 'starting_course_already_reported'
  | 'starting_course_not_in_plan_catalog'
  | 'credit_reported_twice'
export const PROFILE_ISSUE_CODE_VALUES: readonly ProfileIssueCode[] = [
  'unresolved_course_code',
  'starting_course_already_reported',
  'starting_course_not_in_plan_catalog',
  'credit_reported_twice',
]

export interface ProfileIssueModel {
  readonly code: ProfileIssueCode
  readonly message: string
  readonly course_id: number | null
  readonly subject: string | null
  readonly refs: readonly EvidenceRefModel[]
}

export interface ProfileListResponse {
  readonly profiles: readonly ProfileSummaryModel[]
}

/** A local student profile (to find a returning student's saved plan). */
export interface ProfileSummaryModel {
  readonly student_id: number
  readonly display_name: string | null
  readonly state: OnboardingState
  readonly roadmap_ready: boolean
  readonly created_at: string
  readonly updated_at: string
}

/** A selected major or minor with its own effective catalog edition. */
export interface ProgramChoiceModel {
  readonly role: SelectionRole
  readonly program_edition_id: number
  readonly program_key: string
  readonly title: string
  readonly degree_designation: string | null
  readonly catalog_edition_id: number
  readonly provenance_id: number
  readonly selected_at: string
}

export interface ProgramDetailModel {
  readonly summary: ProgramSummaryModel
  readonly catalog_edition: CatalogEditionModel
  readonly requirements: RequirementSetModel | null
  readonly overlap_policies: readonly OverlapPolicyModel[]
  readonly citations: ValuesOf_CitationModel_
}

/** A major or minor as published in one catalog edition. */
export interface ProgramEditionModel {
  readonly program_edition_id: number
  readonly program_id: number
  readonly program_key: string
  readonly catalog_edition_id: number
  readonly university_id: number
  readonly kind: ProgramKind
  readonly title: string
  readonly degree_designation: string | null
  readonly total_units_x100: number | null
  readonly provenance_id: number
}

export type ProgramKind = 'major' | 'minor'
export const PROGRAM_KIND_VALUES: readonly ProgramKind[] = [
  'major',
  'minor',
]

export interface ProgramListResponse {
  readonly catalog_edition_id: number
  readonly programs: readonly ProgramSummaryModel[]
}

export interface ProgramOptionListResponse {
  readonly role: SelectionRole
  readonly programs: readonly ProgramOptionModel[]
}

/** A major or minor offered by the selected catalog edition. */
export interface ProgramOptionModel {
  readonly program_edition_id: number
  readonly program_key: string
  readonly kind: ProgramKind
  readonly title: string
  readonly degree_designation: string | null
  readonly catalog_edition_id: number
  readonly total_units_x100: number | null
  readonly provenance_id: number
  readonly availability: RequirementsAvailability
  readonly selected: boolean
}

export interface ProgramSummaryModel {
  readonly program_edition: ProgramEditionModel
  readonly requirement_set_id: number | null
  readonly availability: RequirementsAvailability
  readonly availability_message: string
  readonly minor_support: MinorSupportModel | null
}

export interface ProposalCourseModel {
  readonly course_id: number
  readonly course_code: string
  readonly title: string | null
  readonly status: string | null
  readonly status_label: string | null
}

/** One course of a request, checked on the roadmap as shown. */
export interface ProposalItemModel {
  readonly position: number
  readonly reference: string
  readonly status: ProposalStatus
  readonly message: string
  readonly course: ProposalCourseModel | null
  readonly candidates: readonly ProposalCourseModel[]
}

/** A validated, uncommitted proposal; nothing has been changed. */
export interface ProposalModel {
  readonly intent: IntentModel
  readonly status: ProposalStatus
  readonly summary: string
  readonly message: string
  readonly course: ProposalCourseModel | null
  readonly candidates: readonly ProposalCourseModel[]
  readonly program: ProposalProgramModel | null
  readonly effects: readonly string[]
  readonly facts: readonly AdvisorFactModel[]
  readonly open_questions: readonly OpenQuestionModel[]
  readonly progress_version: number | null
  readonly items: readonly ProposalItemModel[]
  readonly action: ChatActionModel | null
  /** Always false: proposals are never applied. */
  readonly committed: boolean
  readonly requires_confirmation: boolean
}

export interface ProposalProgramModel {
  readonly program_edition_id: number
  readonly title: string
  readonly kind: string
}

/** Where a confirmation stands after it was cancelled (or found closed). */
export interface ProposalStateModel {
  readonly proposal_id: number
  readonly status: ActionStatus
  readonly rejection_code: string | null
  readonly expires_at: string
  readonly decided_at: string | null
}

export type ProposalStatus = 'ready' | 'tentative' | 'needs_clarification' | 'refused' | 'form_required'
export const PROPOSAL_STATUS_VALUES: readonly ProposalStatus[] = [
  'ready',
  'tentative',
  'needs_clarification',
  'refused',
  'form_required',
]

export type ProposedBy = 'student' | 'assistant'
export const PROPOSED_BY_VALUES: readonly ProposedBy[] = [
  'student',
  'assistant',
]

export type PublicationStatus = 'draft' | 'published' | 'withdrawn'
export const PUBLICATION_STATUS_VALUES: readonly PublicationStatus[] = [
  'draft',
  'published',
  'withdrawn',
]

export interface QuestionStatusModel {
  readonly question: OnboardingQuestionModel
  readonly answer: AnswerKind | null
  readonly answered_at: string | null
  readonly is_answered: boolean
  readonly is_missing: boolean
}

/** Whether the API can serve student and catalog requests now. */
export interface ReadinessResponse {
  readonly status: 'ready' | 'unavailable'
  readonly database: DatabaseReadiness
  readonly catalog: CatalogReadiness
}

/** Why a course, node, or evidence item has its value. */
export type ReasonCode =
  | 'no_requisites'
  | 'requisites_met'
  | 'met_with_co_enrollment'
  | 'requisites_not_met'
  | 'requisites_undetermined'
  | 'rule_missing'
  | 'rule_unparsed'
  | 'rule_not_verified'
  | 'rule_invalid'
  | 'all_met'
  | 'alternative_met'
  | 'not_met'
  | 'no_alternative_met'
  | 'undetermined'
  | 'completed'
  | 'equivalent_credit'
  | 'enrolled_concurrently'
  | 'co_enrollment_available'
  | 'co_enrollment_blocked'
  | 'co_enrollment_undetermined'
  | 'not_completed'
  | 'grade_below_minimum'
  | 'grade_not_comparable'
  | 'grade_not_recorded'
  | 'in_progress_requires_completion'
  | 'attempt_not_passed'
  | 'equivalence_not_verified'
  | 'corequisite_completed_earlier'
  | 'requisite_cycle'
  | 'self_reference'
  | 'dangling_reference'
  | 'reference_mismatch'
  | 'out_of_scope_reference'
  | 'placement_on_record'
  | 'permission_on_record'
  | 'not_verified'
  | 'placement_not_recorded'
  | 'placement_not_matched'
  | 'permission_not_recorded'
  | 'standing_not_evaluated'
  | 'condition_not_evaluated'
  | 'not_credit'
  | 'planned_only'
  | 'experience_only'
  | 'unresolved_record'
  | 'no_matching_condition'
  | 'rule_not_evaluated'
  | 'not_needed'
export const REASON_CODE_VALUES: readonly ReasonCode[] = [
  'no_requisites',
  'requisites_met',
  'met_with_co_enrollment',
  'requisites_not_met',
  'requisites_undetermined',
  'rule_missing',
  'rule_unparsed',
  'rule_not_verified',
  'rule_invalid',
  'all_met',
  'alternative_met',
  'not_met',
  'no_alternative_met',
  'undetermined',
  'completed',
  'equivalent_credit',
  'enrolled_concurrently',
  'co_enrollment_available',
  'co_enrollment_blocked',
  'co_enrollment_undetermined',
  'not_completed',
  'grade_below_minimum',
  'grade_not_comparable',
  'grade_not_recorded',
  'in_progress_requires_completion',
  'attempt_not_passed',
  'equivalence_not_verified',
  'corequisite_completed_earlier',
  'requisite_cycle',
  'self_reference',
  'dangling_reference',
  'reference_mismatch',
  'out_of_scope_reference',
  'placement_on_record',
  'permission_on_record',
  'not_verified',
  'placement_not_recorded',
  'placement_not_matched',
  'permission_not_recorded',
  'standing_not_evaluated',
  'condition_not_evaluated',
  'not_credit',
  'planned_only',
  'experience_only',
  'unresolved_record',
  'no_matching_condition',
  'rule_not_evaluated',
  'not_needed',
]

/** Why a record is allowed or refused. */
export type RecordCode =
  | 'allowed'
  | 'course_not_on_roadmap'
  | 'already_completed'
  | 'not_in_catalog'
  | 'already_planned'
  | 'evidence_already_recorded'
  | 'evidence_not_applicable'
export const RECORD_CODE_VALUES: readonly RecordCode[] = [
  'allowed',
  'course_not_on_roadmap',
  'already_completed',
  'not_in_catalog',
  'already_planned',
  'evidence_already_recorded',
  'evidence_not_applicable',
]

/** Counts of the student's records; a plan change alters none of them. */
export interface RecordSummaryModel {
  readonly course_attempts: number
  readonly external_credits: number
  readonly eligibility_evidence: number
  readonly starting_courses: number
  readonly experiences: number
}

/** Remove the minor; ``program_edition_id`` names the one the student saw. */
export interface RemoveMinorRequest {
  readonly kind: 'remove_minor'
  readonly program_edition_id?: number | null
}

export type ReplyKind = 'explanation' | 'proposal'
export const REPLY_KIND_VALUES: readonly ReplyKind[] = [
  'explanation',
  'proposal',
]

/** Coursework at the university: self-reported unless ``verification``. */
export interface ReportCourseRequest {
  /** A course code such as 'CSC 20' (loose spellings like 'csc20'). */
  readonly course_code: string
  readonly outcome?: AttemptOutcome
  readonly grade?: Grade | null
  readonly term?: TermModel | null
  readonly units_x100?: number | null
  readonly verification?: VerificationModel | null
  readonly unknown_course?: UnknownCoursePolicy
  readonly replaces?: EvidenceRefModel | null
}

/** Experience without academic credit, such as self-taught programming. */
export interface ReportExperienceRequest {
  readonly description: string
  readonly subject?: string | null
  readonly related_course_code?: string | null
  readonly replaces?: EvidenceRefModel | null
}

/** Transfer or exam credit; an equivalent course only when stated. */
export interface ReportExternalCreditRequest {
  readonly kind: ExternalCreditKind
  readonly source_institution_name?: string | null
  readonly source_course_code?: string | null
  readonly source_course_title?: string | null
  readonly exam_name?: string | null
  readonly exam_score?: string | null
  readonly term?: TermModel | null
  readonly units?: CreditUnitsModel | null
  readonly grade?: Grade | null
  readonly equivalence?: EquivalenceClaimModel | null
  readonly verification?: VerificationModel | null
  readonly replaces?: EvidenceRefModel | null
}

/** Placement, prerequisite waiver, or enrollment permission: never credit. */
export interface ReportPlacementRequest {
  readonly kind?: EligibilityEvidenceKind
  readonly course_code?: string | null
  readonly placement_code?: string | null
  readonly description: string
  readonly term?: TermModel | null
  readonly verification?: VerificationModel | null
  readonly replaces?: EvidenceRefModel | null
}

/** One requirement's result, with its uses, options, and subrequirements. */
export interface RequirementAuditModel {
  readonly requirement_group_id: number
  readonly requirement_set_id: number
  readonly parent_group_id: number | null
  readonly scope: RequirementScope
  readonly key: string
  readonly title: string
  readonly rule_kind: RequirementRuleKind
  readonly min_count: number | null
  readonly min_grades: readonly Grade[]
  readonly review_status: ReviewStatus
  readonly source_text: string | null
  readonly provenance_id: number
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly needed: boolean
  readonly items_certain: number
  readonly items_possible: number
  readonly items_required: number | null
  readonly units: UnitProgressModel
  readonly uses: readonly RequirementUseModel[]
  readonly possible: readonly RequirementUseModel[]
  readonly options: readonly OptionAuditModel[]
  readonly constraints: readonly ConstraintAuditModel[]
  readonly children: readonly RequirementAuditModel[]
}

export type RequirementConstraintKind =
  | 'min_grade'
  | 'min_gpa'
  | 'min_total_units'
  | 'min_upper_division_units'
  | 'min_residency_units'
  | 'max_units'
  | 'other'
export const REQUIREMENT_CONSTRAINT_KIND_VALUES: readonly RequirementConstraintKind[] = [
  'min_grade',
  'min_gpa',
  'min_total_units',
  'min_upper_division_units',
  'min_residency_units',
  'max_units',
  'other',
]

export interface RequirementConstraintModel {
  readonly requirement_constraint_id: number
  readonly requirement_set_id: number
  readonly requirement_group_id: number | null
  readonly kind: RequirementConstraintKind
  readonly value_x100: number | null
  readonly grade_value: Grade | null
  readonly review_status: ReviewStatus
  readonly source_text: string
  readonly provenance_id: number
}

/** One requirement with its options and nested requirements. */
export interface RequirementGroupModel {
  readonly requirement_group_id: number
  readonly requirement_set_id: number
  readonly catalog_edition_id: number
  readonly parent_group_id: number | null
  readonly position: number
  readonly key: string
  readonly title: string
  readonly rule_kind: RequirementRuleKind
  readonly min_count: number | null
  readonly min_units_x100: number | null
  readonly min_grade: Grade | null
  readonly review_status: ReviewStatus
  readonly source_text: string | null
  readonly provenance_id: number
  readonly options: readonly RequirementOptionModel[]
  readonly constraints: readonly RequirementConstraintModel[]
  readonly children: readonly RequirementGroupModel[]
}

/** One requirement group that names a course or uses credit for it. */
export interface RequirementLinkModel {
  readonly scope: RequirementScope
  readonly requirement_set_id: number
  readonly requirement_group_id: number
  readonly requirement_option_id: number | null
  readonly title: string
  readonly rule_kind: RequirementRuleKind
  readonly alternative: boolean
  readonly listed: boolean
  readonly excluded: boolean
  readonly use: UseKind | null
  readonly review_status: ReviewStatus
  readonly provenance_id: number
  readonly requirement_status: RequirementResultStatus | null
  readonly needed: boolean
}

export type RequirementOptionKind = 'course' | 'course_filter' | 'any_course'
export const REQUIREMENT_OPTION_KIND_VALUES: readonly RequirementOptionKind[] = [
  'course',
  'course_filter',
  'any_course',
]

/** A course, a course filter, or any course, as a group states it. */
export interface RequirementOptionModel {
  readonly requirement_option_id: number
  readonly position: number
  readonly kind: RequirementOptionKind
  readonly course_version_id: number | null
  readonly course_id: number | null
  readonly course_code: string | null
  readonly subject_code: string | null
  readonly division: Division | null
  readonly attribute_code: string | null
  readonly is_exclusion: boolean
}

export type RequirementResultStatus = 'satisfied' | 'partially_satisfied' | 'not_satisfied' | 'undetermined'
export const REQUIREMENT_RESULT_STATUS_VALUES: readonly RequirementResultStatus[] = [
  'satisfied',
  'partially_satisfied',
  'not_satisfied',
  'undetermined',
]

export type RequirementRuleKind = 'all_of' | 'choose_count' | 'choose_units' | 'unstructured'
export const REQUIREMENT_RULE_KIND_VALUES: readonly RequirementRuleKind[] = [
  'all_of',
  'choose_count',
  'choose_units',
  'unstructured',
]

export type RequirementScope = 'major' | 'minor' | 'general_education' | 'graduation'
export const REQUIREMENT_SCOPE_VALUES: readonly RequirementScope[] = [
  'major',
  'minor',
  'general_education',
  'graduation',
]

export interface RequirementSetModel {
  readonly requirement_set_id: number
  readonly catalog_edition_id: number
  readonly scope: RequirementScope
  readonly program_edition_id: number | null
  readonly key: string
  readonly title: string
  readonly review_status: ReviewStatus
  readonly source_text: string | null
  readonly provenance_id: number
  readonly constraints: readonly RequirementConstraintModel[]
  readonly groups: readonly RequirementGroupModel[]
}

/** A top-level requirement and its result. */
export interface RequirementSummaryModel {
  readonly scope: RequirementScope
  readonly requirement_set_id: number
  readonly set_title: string
  readonly requirement_group_id: number
  readonly title: string
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly review_status: ReviewStatus
  readonly provenance_id: number
}

export interface RequirementTallyModel {
  readonly total: number
  readonly satisfied: number
  readonly partially_satisfied: number
  readonly not_satisfied: number
  readonly undetermined: number
}

/** How one credit is (or might be) used by one requirement. */
export interface RequirementUseModel {
  readonly credit: CreditRefModel
  readonly course_id: number | null
  readonly course_code: string | null
  readonly scope: RequirementScope
  readonly requirement_set_id: number
  readonly requirement_group_id: number
  readonly requirement_title: string
  readonly requirement_option_id: number | null
  readonly kind: UseKind
  readonly reason: AuditReason
  readonly overlap_policy_id: number | null
  readonly is_certain: boolean
}

/** How complete the stored rules of a program are (not an audit result). */
export type RequirementsAvailability = 'verified' | 'needs_review' | 'missing'
export const REQUIREMENTS_AVAILABILITY_VALUES: readonly RequirementsAvailability[] = [
  'verified',
  'needs_review',
  'missing',
]

/** ``all_of`` or ``any_of`` over child nodes, in source order. */
export interface RequisiteGroupModel {
  readonly node_id: number
  readonly position: number
  readonly kind: 'all_of' | 'any_of'
  readonly children: readonly RequisiteNodeModel[]
}

export type RequisiteNodeKind =
  | 'all_of'
  | 'any_of'
  | 'course'
  | 'placement'
  | 'permission'
  | 'standing'
  | 'other'
export const REQUISITE_NODE_KIND_VALUES: readonly RequisiteNodeKind[] = [
  'all_of',
  'any_of',
  'course',
  'placement',
  'permission',
  'standing',
  'other',
]

export type RequisiteNodeModel = RequisiteGroupModel | CourseRequisiteModel | ConditionRequisiteModel

export interface RequisiteRuleModel {
  readonly requisite_rule_id: number
  readonly course_version_id: number
  readonly catalog_edition_id: number
  readonly structure: RequisiteStructure
  readonly review_status: ReviewStatus
  readonly source_text: string | null
  readonly provenance_id: number
  readonly root: RequisiteNodeModel | null
}

/**
 * How a course's published requisite rule can be used (not a column).
 *
 * Only ``no_requisites`` and ``verified`` rules can make a course
 * available; every other state makes its eligibility "needs review".
 */
export type RequisiteState =
  | 'no_requisites'
  | 'verified'
  | 'needs_review'
  | 'unparsed'
  | 'invalid'
  | 'missing'
export const REQUISITE_STATE_VALUES: readonly RequisiteState[] = [
  'no_requisites',
  'verified',
  'needs_review',
  'unparsed',
  'invalid',
  'missing',
]

export type RequisiteStructure = 'none' | 'expression' | 'unparsed'
export const REQUISITE_STRUCTURE_VALUES: readonly RequisiteStructure[] = [
  'none',
  'expression',
  'unparsed',
]

/** A course's published requisite rule and how it can be used. */
export interface RequisiteSummaryModel {
  readonly state: RequisiteState
  readonly message: string
  readonly rule: RequisiteRuleModel | null
  readonly problems: readonly CatalogDiagnosticModel[]
}

/** When a required course must be taken relative to the dependent course. */
export type RequisiteTiming = 'prior' | 'prior_or_concurrent' | 'concurrent'
export const REQUISITE_TIMING_VALUES: readonly RequisiteTiming[] = [
  'prior',
  'prior_or_concurrent',
  'concurrent',
]

export type ResolutionStatus = 'resolved' | 'ambiguous' | 'not_found' | 'mismatch'
export const RESOLUTION_STATUS_VALUES: readonly ResolutionStatus[] = [
  'resolved',
  'ambiguous',
  'not_found',
  'mismatch',
]

export interface RetractionModel {
  readonly retracted_at: string
  readonly action_request_id: number | null
}

export type RetrievalMode = 'lexical' | 'hybrid'
export const RETRIEVAL_MODE_VALUES: readonly RetrievalMode[] = [
  'lexical',
  'hybrid',
]

export interface RetrievalSummaryModel {
  readonly status: EvidenceStatus
  readonly mode: RetrievalMode
  readonly fallback_reason: FallbackReason | null
  readonly unanswered: string | null
}

export type ReviewDecision = 'pending' | 'approved'
export const REVIEW_DECISION_VALUES: readonly ReviewDecision[] = [
  'pending',
  'approved',
]

/** Whether a catalog rule was checked against an approved source statement. */
export type ReviewStatus = 'verified' | 'needs_review'
export const REVIEW_STATUS_VALUES: readonly ReviewStatus[] = [
  'verified',
  'needs_review',
]

/** Which pathway a roadmap view emphasizes (``all`` is the default). */
export type RoadmapFilter = 'all' | 'major' | 'minor' | 'shared' | 'general_education' | 'graduation'
export const ROADMAP_FILTER_VALUES: readonly RoadmapFilter[] = [
  'all',
  'major',
  'minor',
  'shared',
  'general_education',
  'graduation',
]

export interface RoadmapGraphModel {
  readonly plan: DegreePlanSpecModel
  readonly student_id: number
  readonly university_id: number
  readonly progress_version: number
  readonly nodes: readonly CourseNodeModel[]
  readonly edges: readonly PrerequisiteEdgeModel[]
  readonly diagnostics: readonly CatalogDiagnosticModel[]
  readonly is_acyclic: boolean
}

/** Everything both roadmap views render, from one consistent read. */
export interface RoadmapResponse {
  readonly student_id: number
  readonly progress_version: number
  readonly plan: CombinedPlanModel
  readonly check: PlanCheckModel
  readonly progress: PlanProgressModel
  readonly roadmap: RoadmapGraphModel
  readonly courses: readonly CourseStateModel[]
  readonly pathways: readonly PathwayViewModel[]
}

/** An ``all_of`` or ``any_of`` group of the rule around an edge's leaf. */
export interface RuleGroupModel {
  readonly node_id: number
  readonly kind: RequisiteNodeKind
  readonly size: number
}

export interface RuleGroupStepModel {
  readonly node_id: number
  readonly kind: RequisiteNodeKind
}

/** What an evidence item counts as when it meets a requirement. */
export type SatisfactionBasis =
  | 'institutional_completion'
  | 'concurrent_enrollment'
  | 'transfer_credit'
  | 'exam_credit'
  | 'placement'
  | 'enrollment_permission'
  | 'prerequisite_waiver'
export const SATISFACTION_BASIS_VALUES: readonly SatisfactionBasis[] = [
  'institutional_completion',
  'concurrent_enrollment',
  'transfer_credit',
  'exam_credit',
  'placement',
  'enrollment_permission',
  'prerequisite_waiver',
]

export interface ScopePageModel {
  readonly role: ScopeRole
  readonly source_kind: string
  readonly program_key: string | null
  readonly catalog_edition: string
}

/** Progress toward one body of rules. */
export interface ScopeProgressModel {
  readonly scope: RequirementScope
  readonly program_edition: ProgramEditionModel | null
  readonly catalog_edition_id: number
  readonly availability: RequirementsAvailability
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly definitive: boolean
  readonly requirements: readonly RequirementSummaryModel[]
  readonly counted_courses: readonly number[]
  readonly units: UnitProgressModel
  readonly shared_courses: readonly number[]
  readonly tally: RequirementTallyModel
}

/** Why a page is in the scope. */
export type ScopeRole = 'major' | 'minor' | 'catalog'
export const SCOPE_ROLE_VALUES: readonly ScopeRole[] = [
  'major',
  'minor',
  'catalog',
]

/** The slot a program fills in a plan; it must match the program's kind. */
export type SelectionRole = 'major' | 'minor'
export const SELECTION_ROLE_VALUES: readonly SelectionRole[] = [
  'major',
  'minor',
]

/** Discovery document served at ``/``. */
export interface ServiceIndex {
  readonly service: string
  readonly version: string
  readonly health_url: string
  readonly docs_url: string
}

export interface SetAuditModel {
  readonly requirement_set_id: number
  readonly catalog_edition_id: number
  readonly scope: RequirementScope
  readonly key: string
  readonly title: string
  readonly review_status: ReviewStatus
  readonly source_text: string | null
  readonly provenance_id: number
  readonly availability: RequirementsAvailability
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly units: UnitProgressModel
  readonly constraints: readonly ConstraintAuditModel[]
  readonly groups: readonly RequirementAuditModel[]
}

/** A course that counts, or might count, in two or more scopes. */
export interface SharedCourseModel {
  readonly course_id: number
  readonly course_code: string | null
  readonly counted_in: readonly RequirementScope[]
  readonly possible_in: readonly RequirementScope[]
  readonly uses: readonly RequirementUseModel[]
  readonly possible: readonly RequirementUseModel[]
  readonly certain: boolean
  readonly shared_by_policy: boolean
  readonly sharing_undetermined: boolean
}

/** Why sharing has its outcome. */
export type SharingBasis =
  | 'policy'
  | 'same_requirement_set'
  | 'no_policy'
  | 'policy_pending_review'
  | 'conflicting_policies'
  | 'limit_not_evaluated'
export const SHARING_BASIS_VALUES: readonly SharingBasis[] = [
  'policy',
  'same_requirement_set',
  'no_policy',
  'policy_pending_review',
  'conflicting_policies',
  'limit_not_evaluated',
]

export interface SharingDecisionModel {
  readonly outcome: SharingOutcome
  readonly basis: SharingBasis
  readonly policy_ids: readonly number[]
}

export type SharingOutcome = 'allowed' | 'limited' | 'prohibited' | 'undetermined'
export const SHARING_OUTCOME_VALUES: readonly SharingOutcome[] = [
  'allowed',
  'limited',
  'prohibited',
  'undetermined',
]

/** One body of rules: the major, the minor, general education, graduation. */
export interface SourceAuditModel {
  readonly scope: RequirementScope
  readonly catalog_edition_id: number
  readonly program_edition: ProgramEditionModel | null
  readonly availability: RequirementsAvailability
  readonly status: RequirementResultStatus
  readonly reason: AuditReason
  readonly message: string
  readonly units: UnitProgressModel
  readonly counted_courses: readonly number[]
  readonly sets: readonly SetAuditModel[]
}

/** The archived bytes a citation points into (content not included). */
export interface SourceDocumentModel {
  readonly sha256: string
  readonly media_type: string
  readonly byte_length: number
  readonly archived_at: string
}

/** One retrieval of an official page. */
export interface SourceRetrievalModel {
  readonly source_retrieval_id: number
  readonly requested_url: string
  readonly final_url: string
  readonly retrieved_at: string
  readonly stated_catalog_edition: string | null
  readonly document: SourceDocumentModel
}

/** A planned starting course: never a completion, credit, or eligibility. */
export interface StartingCourseModel {
  readonly subject_code: string
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly context_catalog_edition_id: number
  readonly source: EvidenceSourceModel
  readonly created_at: string
  readonly updated_at: string
}

/** ``provided`` with a course of the subject, or ``none`` / ``unsure``. */
export interface StartingCourseRequest {
  readonly answer: AnswerKind
  readonly course_code?: string | null
}

/** Where the student plans to start a subject: a plan, never a completion. */
export interface StartingPointEntryModel {
  readonly subject: string
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly context_catalog_edition_id: number
  readonly listed_in_plan_catalog: boolean
  readonly origin: EvidenceOrigin
  readonly recorded_at: string
  readonly classification: EvidenceClassification
}

export interface StartingPointListResponse {
  readonly subjects: readonly SubjectStartingPointsModel[]
}

/**
 * A suggested starting course the selected catalog edition lists.
 *
 * Being listed says nothing about prerequisites, availability, or credit.
 */
export interface StartingPointOptionModel {
  readonly subject: string
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly title: string
  readonly min_units_x100: number
  readonly max_units_x100: number
  readonly catalog_edition_id: number
  readonly provenance_id: number
}

export interface StartingPointResultModel {
  readonly snapshot: OnboardingSnapshotModel
  readonly starting_point: StartingPointEntryModel | null
  readonly changed: boolean
}

export interface StatementModel {
  readonly text: string
  readonly sources: readonly string[]
}

export interface StatusChangeModel {
  readonly course_id: number
  /** A course code: subject and catalog number, e.g. 'CSC 20'. */
  readonly course_code: string
  readonly before: DisplayStatus | null
  readonly after: DisplayStatus | null
  readonly message: string
}

export type StatusColor = 'green' | 'orange' | 'yellow' | 'red' | 'neutral'
export const STATUS_COLOR_VALUES: readonly StatusColor[] = [
  'green',
  'orange',
  'yellow',
  'red',
  'neutral',
]

/** Everything the student reported, normalized and labeled by kind. */
export interface StudentAcademicProfileModel {
  readonly student_id: number
  readonly display_name: string | null
  readonly progress_version: number
  readonly plan: PlanSummaryModel | null
  readonly starting_points: readonly StartingPointEntryModel[]
  readonly coursework: readonly CourseworkEntryModel[]
  readonly external_credits: readonly ExternalCreditEntryModel[]
  readonly placements: readonly PlacementEntryModel[]
  readonly experiences: readonly ExperienceEntryModel[]
  readonly prior_coursework_note: string | null
  readonly issues: readonly ProfileIssueModel[]
  readonly has_history: boolean
}

export interface SubjectStartingPointsModel {
  readonly subject: string
  readonly options: readonly StartingPointOptionModel[]
  readonly unlisted_examples: readonly string[]
  readonly selected: StartingPointEntryModel | null
}

/** An academic term, such as fall 2024. */
export interface TermModel {
  readonly season: TermSeason
  readonly year: number
}

export type TermSeason = 'winter' | 'spring' | 'summer' | 'fall'
export const TERM_SEASON_VALUES: readonly TermSeason[] = [
  'winter',
  'spring',
  'summer',
  'fall',
]

/** Why a transition is allowed, needs confirmation, or is refused. */
export type TransitionCode =
  | 'allowed'
  | 'course_not_on_roadmap'
  | 'already_completed'
  | 'course_locked'
  | 'eligibility_unknown'
  | 'course_in_progress'
  | 'term_already_recorded'
  | 'corequisites_required'
  | 'corequisites_changed'
  | 'not_completed'
  | 'verified_record'
  | 'external_credit'
  | 'dependents_require_confirmation'
  | 'dependents_changed'
  | 'dependent_not_reversible'
export const TRANSITION_CODE_VALUES: readonly TransitionCode[] = [
  'allowed',
  'course_not_on_roadmap',
  'already_completed',
  'course_locked',
  'eligibility_unknown',
  'course_in_progress',
  'term_already_recorded',
  'corequisites_required',
  'corequisites_changed',
  'not_completed',
  'verified_record',
  'external_credit',
  'dependents_require_confirmation',
  'dependents_changed',
  'dependent_not_reversible',
]

/** Whether marking or reversing a course is allowed, and why. */
export interface TransitionDecisionModel {
  readonly action: CourseAction
  readonly course_id: number
  readonly course_code: string | null
  readonly status: DisplayStatus | null
  readonly code: TransitionCode
  readonly message: string
  readonly verdict: Verdict
  readonly allowed: boolean
  readonly eligibility: EligibilityResultModel | null
  readonly completion: CourseCompletionModel | null
  readonly completions: readonly PlannedCompletionModel[]
  readonly retractions: readonly PlannedRetractionModel[]
  readonly dependents: readonly AffectedCompletionModel[]
  readonly kept: readonly AffectedCompletionModel[]
  readonly notices: readonly string[]
  readonly confirmation: readonly number[]
}

/** Units (x100) that certainly count, and how many more might. */
export interface UnitProgressModel {
  readonly certain_x100: number
  readonly possible_x100: number | null
  readonly required_x100: number | null
}

export type UnitSystem = 'semester' | 'quarter'
export const UNIT_SYSTEM_VALUES: readonly UnitSystem[] = [
  'semester',
  'quarter',
]

export interface UniversityCatalogsModel {
  readonly university: UniversityModel
  readonly catalog_editions: readonly CatalogEditionModel[]
}

export interface UniversityListResponse {
  readonly universities: readonly UniversityCatalogsModel[]
  readonly published_catalog_editions: number
  readonly notice: string | null
}

export interface UniversityModel {
  readonly university_id: number
  readonly key: string
  readonly name: string
  readonly short_name: string | null
}

/**
 * What to do with a course code the selected catalog edition does not list.
 *
 * Only coursework at the university can be held: it keeps the reported code
 * until a reviewer resolves it. Starting courses, equivalences, placement
 * targets, and related courses must always be listed.
 */
export type UnknownCoursePolicy = 'reject' | 'hold_as_unverified_claim'
export const UNKNOWN_COURSE_POLICY_VALUES: readonly UnknownCoursePolicy[] = [
  'reject',
  'hold_as_unverified_claim',
]

/** How one credit is (or might be) used for one requirement group. */
export type UseKind = 'primary' | 'shared_by_policy' | 'possible'
export const USE_KIND_VALUES: readonly UseKind[] = [
  'primary',
  'shared_by_policy',
  'possible',
]

export type ValidationError = {
  readonly loc: readonly (string | number)[]
  readonly msg: string
  readonly type: string
  readonly input?: unknown
  readonly ctx?: Readonly<Record<string, unknown>>
} & Readonly<Record<string, unknown>>

export type ValuesOf_CitationModel_ = readonly CitationModel[]

export type Verdict = 'allowed' | 'confirmation_required' | 'refused'
export const VERDICT_VALUES: readonly Verdict[] = [
  'allowed',
  'confirmation_required',
  'refused',
]

/** What was checked to verify a record (for example an official transcript). */
export interface VerificationModel {
  readonly source: string
  readonly verified_at: string
}

export type VerificationStatus = 'self_reported' | 'verified'
export const VERIFICATION_STATUS_VALUES: readonly VerificationStatus[] = [
  'self_reported',
  'verified',
]

// ---------------------------------------------------------------------------
// Operations
// ---------------------------------------------------------------------------

/**
 * Every operation by path and HTTP method. `never` marks a part the operation does not have;
 * `response` is the body of its success status.
 */
export interface ApiPaths {
  readonly '/': {
    /** List the API's discovery links */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: ServiceIndex
    }
  }
  readonly '/api/v1/catalogs/{catalog_edition_id}': {
    /** Get a published catalog edition and the statement that names it */
    readonly get: {
      readonly pathParams: {
        /** A published catalog edition (year). */
        readonly catalog_edition_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: CatalogEditionDetailModel
    }
  }
  readonly '/api/v1/catalogs/{catalog_edition_id}/courses': {
    /** List the courses a published catalog edition describes */
    readonly get: {
      readonly pathParams: {
        /** A published catalog edition (year). */
        readonly catalog_edition_id: number
      }
      readonly queryParams: {
        /** Only courses of one subject, e.g. CSC. */
        readonly subject?: string | null
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: CourseListResponse
    }
  }
  readonly '/api/v1/catalogs/{catalog_edition_id}/courses/{course_id}': {
    /** Get a course as a published edition describes it, with its requisites */
    readonly get: {
      readonly pathParams: {
        /** A published catalog edition (year). */
        readonly catalog_edition_id: number
        /** A course (stable across editions). */
        readonly course_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: CourseCatalogDetailModel
    }
  }
  readonly '/api/v1/catalogs/{catalog_edition_id}/courses/{course_id}/prerequisites': {
    /** Get every published requisite rule that leads to a course */
    readonly get: {
      readonly pathParams: {
        /** A published catalog edition (year). */
        readonly catalog_edition_id: number
        /** A course (stable across editions). */
        readonly course_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: PrerequisiteMapModel
    }
  }
  readonly '/api/v1/catalogs/{catalog_edition_id}/programs': {
    /** List the majors and minors of a published catalog edition */
    readonly get: {
      readonly pathParams: {
        /** A published catalog edition (year). */
        readonly catalog_edition_id: number
      }
      readonly queryParams: {
        /** Only majors or only minors. */
        readonly kind?: ProgramKind | null
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: ProgramListResponse
    }
  }
  readonly '/api/v1/citations': {
    /** Get several source citations by id */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: {
        /** Repeat for each citation: ?id=1&id=2. */
        readonly id: readonly number[]
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: CitationListResponse
    }
  }
  readonly '/api/v1/citations/{source_citation_id}': {
    /** Get a source citation: the official statement behind a catalog fact */
    readonly get: {
      readonly pathParams: {
        readonly source_citation_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: CitationModel
    }
  }
  readonly '/api/v1/health': {
    /** Report that the API process is running */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: HealthResponse
    }
  }
  readonly '/api/v1/health/assistant': {
    /** Report whether the optional local AI advisor is available */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: {
        /** Check again now instead of reusing the last answer. */
        readonly refresh?: boolean
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: AssistantStatusResponse
    }
  }
  readonly '/api/v1/health/ready': {
    /** Report whether the database and catalog data are ready */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: ReadinessResponse
    }
  }
  readonly '/api/v1/programs/{program_edition_id}': {
    /** Get a program's published requirements, policies, and sources */
    readonly get: {
      readonly pathParams: {
        /** A major or minor in one edition. */
        readonly program_edition_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: ProgramDetailModel
    }
  }
  readonly '/api/v1/students': {
    /** List the local student profiles */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: ProfileListResponse
    }
    /** Create a profile and open its onboarding */
    readonly post: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: CreateStudentRequest
      readonly status: 201
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}': {
    /** Get a student's onboarding state, questions, and academic profile */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/advisor/messages': {
    /** Ask the advisor a question, or propose a change (never applied) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: AdvisorMessageRequest
      readonly status: 200
      readonly response: AdvisorReplyResponse
    }
  }
  readonly '/api/v1/students/{student_id}/audit': {
    /** Audit earned credit against the current plan */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: AuditResponse
    }
  }
  readonly '/api/v1/students/{student_id}/audit/history': {
    /** List the stored audit snapshots, oldest first */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: AuditHistoryResponse
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/batch/cancel': {
    /** Decline a previewed multi-course request */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandBatchCancelRequest
      readonly status: 200
      readonly response: ProposalStateModel
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/batch/confirm': {
    /** Confirm every ready change of a multi-course request (once, atomically) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandBatchConfirmRequest
      readonly status: 200
      readonly response: CourseCommandBatchOutcomeResponse
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/batch/preview': {
    /** Preview several course changes named in one chat request */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandBatchPreviewRequest
      readonly status: 200
      readonly response: CourseCommandBatchPreviewResponse
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/cancel': {
    /** Decline a previewed course change */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandCancelRequest
      readonly status: 200
      readonly response: ProposalStateModel
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/confirm': {
    /** Confirm a previewed course change (once, atomically) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandConfirmRequest
      readonly status: 200
      readonly response: CourseCommandOutcomeResponse
    }
  }
  readonly '/api/v1/students/{student_id}/course-commands/preview': {
    /** Preview a course change: resolve, decide, and show its effect */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: CourseCommandPreviewRequest
      readonly status: 200
      readonly response: CourseCommandPreviewResponse
    }
  }
  readonly '/api/v1/students/{student_id}/courses/{course_id}': {
    /** Get one roadmap course with both of its transitions decided */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
        /** A course (stable across editions). */
        readonly course_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: CourseDetailResponse
    }
  }
  readonly '/api/v1/students/{student_id}/evidence': {
    /** Find cited official catalog text for a question */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: {
        /** The question, in plain words. */
        readonly q: string
        readonly limit?: number
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: EvidenceResponse
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/catalog-year': {
    /** Choose the university and a published catalog year */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ChooseCatalogYearRequest
      readonly status: 200
      readonly response: PlanAnswerResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/complete': {
    /** Complete onboarding (all required questions answered) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/answer': {
    /** Answer the history question with 'none' or 'unsure' */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: AcademicHistoryAnswerRequest
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/coursework': {
    /** Report coursework taken at the university */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ReportCourseRequest
      readonly status: 201
      readonly response: EvidenceResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/experiences': {
    /** Report experience without academic credit */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ReportExperienceRequest
      readonly status: 201
      readonly response: EvidenceResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/external-credits': {
    /** Report transfer, AP, IB, CLEP, or other exam credit */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ReportExternalCreditRequest
      readonly status: 201
      readonly response: EvidenceResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/note': {
    /** Set or clear the optional, unverified prior-coursework note */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: PriorCourseworkNoteRequest
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/placements': {
    /** Report a placement, prerequisite waiver, or enrollment permission */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ReportPlacementRequest
      readonly status: 201
      readonly response: EvidenceResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/history/{kind}/{record_id}': {
    /** Retract a history record (kept as retracted history) */
    readonly delete: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
        /** The kind of record. */
        readonly kind: EvidenceRecordKind
        readonly record_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: EvidenceResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/major': {
    /** Select or switch the major (academic history is never touched) */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: ChooseMajorRequest
      readonly status: 200
      readonly response: PlanAnswerResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/minor': {
    /** Answer the optional minor question */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: AnswerMinorRequest
      readonly status: 200
      readonly response: PlanAnswerResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/programs': {
    /** List the majors or minors of the student's catalog year */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: {
        /** major or minor */
        readonly role: SelectionRole
      }
      readonly requestBody: never
      readonly status: 200
      readonly response: ProgramOptionListResponse
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/save-and-exit': {
    /** Close the session, keeping every answer */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/session': {
    /** Open onboarding, or resume the open session */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/starting-points': {
    /** Suggested starting courses the selected catalog year lists */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: StartingPointListResponse
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/starting-points/{subject}': {
    /** Set, or skip, the planned starting course of a subject */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
        /** A subject code such as CSC. */
        readonly subject: string
      }
      readonly queryParams: never
      readonly requestBody: StartingCourseRequest
      readonly status: 200
      readonly response: StartingPointResultModel
    }
  }
  readonly '/api/v1/students/{student_id}/onboarding/step': {
    /** Remember the step the student is on */
    readonly put: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: MoveToStepRequest
      readonly status: 200
      readonly response: OnboardingSnapshotModel
    }
  }
  readonly '/api/v1/students/{student_id}/plan': {
    /** Get the plan, its combination check, and separate progress */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: PlanResponse
    }
  }
  readonly '/api/v1/students/{student_id}/plan/changes/confirm': {
    /** Confirm a previewed plan change (once, atomically) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: PlanChangeConfirmRequest
      readonly status: 200
      readonly response: PlanChangeOutcomeResponse
    }
  }
  readonly '/api/v1/students/{student_id}/plan/changes/preview': {
    /** Preview a major, catalog-year, or minor change (writes nothing) */
    readonly post: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: PlanChangePreviewRequest
      readonly status: 200
      readonly response: PlanChangePreviewResponse
    }
  }
  readonly '/api/v1/students/{student_id}/plan/history': {
    /** List every change of the plan, oldest first */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: PlanHistoryResponse
    }
  }
  readonly '/api/v1/students/{student_id}/plan/minor-options': {
    /** List the minors of the catalog year and how each would combine */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: MinorOptionListResponse
    }
  }
  readonly '/api/v1/students/{student_id}/roadmap': {
    /** Get the combined roadmap: graph, statuses, actions, and progress */
    readonly get: {
      readonly pathParams: {
        /** The id of the local student profile. */
        readonly student_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: RoadmapResponse
    }
  }
  readonly '/api/v1/universities': {
    /** List universities and their published catalog years */
    readonly get: {
      readonly pathParams: never
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: UniversityListResponse
    }
  }
  readonly '/api/v1/universities/{university_id}': {
    /** Get a university and its published catalog years */
    readonly get: {
      readonly pathParams: {
        readonly university_id: number
      }
      readonly queryParams: never
      readonly requestBody: never
      readonly status: 200
      readonly response: UniversityCatalogsModel
    }
  }
}
