/**
 * Course commands: the one preview -> confirm path that roadmap nodes and
 * chat requests use to change a course's state.
 *
 * A preview resolves, decides, and evaluates a change without writing
 * anything; a change that can be made returns a one-time confirmation token.
 * Confirming sends that token with the preview's `progress_version`, exactly
 * the consent the preview asked for, and an idempotency key chosen per
 * preview: a retried confirmation replays the first outcome instead of
 * writing twice, and a stale preview is refused (409). Tokens travel only in
 * request bodies. Everything recorded this way is self-reported planning
 * data, never a verified transcript entry.
 */
import type {
  BatchCommandRequest,
  CourseCommandBatchOutcomeResponse,
  CourseCommandBatchPreviewResponse,
  CourseCommandOutcomeResponse,
  CourseCommandPreviewRequest,
  CourseCommandPreviewResponse,
  Grade,
  ProposalStateModel,
} from './generated/contract.ts'
import { apiRequest } from './http.ts'

/** The two node interactions of the roadmap (records and placements come later). */
export type NodeOperation = Extract<CourseCommandPreviewRequest['operation'], 'mark_completed' | 'reverse_completion'>

export interface NodeCommand {
  readonly operation: NodeOperation
  readonly courseId: number
  /** `mark_completed` only: the grade as the student states it (optional). */
  readonly grade?: Grade | null
  /** The roadmap version the student was looking at; a newer one is refused as stale. */
  readonly expectedProgressVersion?: number
}

export function previewCourseCommand(
  studentId: number,
  command: NodeCommand,
  signal?: AbortSignal,
): Promise<CourseCommandPreviewResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/preview', {
    pathParams: { student_id: studentId },
    body: {
      operation: command.operation,
      course: { course_id: command.courseId },
      grade: command.operation === 'mark_completed' ? (command.grade ?? null) : null,
      source: 'node',
      expected_progress_version: command.expectedProgressVersion ?? null,
    },
    signal,
  })
}

export interface CourseCommandConfirmation {
  readonly token: string
  readonly progressVersion: number
  /** Exactly the course ids of the preview's `confirmation.consent`. */
  readonly consent: readonly number[]
  readonly idempotencyKey: string
}

export function confirmCourseCommand(
  studentId: number,
  confirmation: CourseCommandConfirmation,
  signal?: AbortSignal,
): Promise<CourseCommandOutcomeResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/confirm', {
    pathParams: { student_id: studentId },
    body: {
      token: confirmation.token,
      idempotency_key: confirmation.idempotencyKey,
      expected_progress_version: confirmation.progressVersion,
      consent: confirmation.consent,
      source: 'node',
    },
    signal,
  })
}

/** Declines a previewed change; cancelling again changes nothing. */
export function cancelCourseCommand(studentId: number, token: string, signal?: AbortSignal): Promise<ProposalStateModel> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/cancel', {
    pathParams: { student_id: studentId },
    body: { token, source: 'node' },
    signal,
  })
}

/**
 * Several courses named in one chat request ("I completed CSC 15 and MATH 30"),
 * previewed together by the same service as a node. Each course is decided as
 * its node would decide it; the ready ones share one one-time confirmation.
 * Nothing academic is written. The backend records it as proposed by the
 * assistant; only the student confirms.
 */
export function previewChatCommands(
  studentId: number,
  items: readonly BatchCommandRequest[],
  expectedProgressVersion: number | null,
  signal?: AbortSignal,
): Promise<CourseCommandBatchPreviewResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/batch/preview', {
    pathParams: { student_id: studentId },
    body: { items, source: 'chat', expected_progress_version: expectedProgressVersion },
    signal,
  })
}

/** Applies every ready change of a chat preview in one transaction, once (a retry replays). */
export function confirmChatCommands(
  studentId: number,
  confirmation: CourseCommandConfirmation,
  signal?: AbortSignal,
): Promise<CourseCommandBatchOutcomeResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/batch/confirm', {
    pathParams: { student_id: studentId },
    body: {
      token: confirmation.token,
      idempotency_key: confirmation.idempotencyKey,
      expected_progress_version: confirmation.progressVersion,
      consent: confirmation.consent,
      source: 'chat',
    },
    signal,
  })
}

/** Declines a chat preview (every change of it); cancelling again changes nothing. */
export function cancelChatCommands(studentId: number, token: string, signal?: AbortSignal): Promise<ProposalStateModel> {
  return apiRequest('post', '/api/v1/students/{student_id}/course-commands/batch/cancel', {
    pathParams: { student_id: studentId },
    body: { token, source: 'chat' },
    signal,
  })
}
