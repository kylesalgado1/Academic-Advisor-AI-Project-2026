/**
 * Degree-plan changes after onboarding (major, catalog year, optional minor).
 *
 * A change is previewed first (nothing is written), then confirmed with the
 * preview's `progress_version` and an idempotency key: a stale preview is
 * refused (409 `stale_progress_version`) and a repeated confirmation with the
 * same key replays the first outcome instead of applying twice.
 */
import type {
  MinorOptionListResponse,
  PlanChangeChannel,
  PlanChangeOutcomeResponse,
  PlanChangePreviewRequest,
  PlanChangePreviewResponse,
} from './generated/contract.ts'
import { apiRequest } from './http.ts'

export type PlanChange = PlanChangePreviewRequest['change']

/**
 * The minors of the student's catalog year, each with its publication status
 * and the check of the current plan with it (`selectable` is false when the
 * published rules would refuse it, for example before a major is chosen).
 */
export function listMinorOptions(studentId: number, signal?: AbortSignal): Promise<MinorOptionListResponse> {
  return apiRequest('get', '/api/v1/students/{student_id}/plan/minor-options', {
    pathParams: { student_id: studentId },
    signal,
  })
}

export function previewPlanChange(
  studentId: number,
  change: PlanChange,
  signal?: AbortSignal,
): Promise<PlanChangePreviewResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/plan/changes/preview', {
    pathParams: { student_id: studentId },
    body: { change },
    signal,
  })
}

/**
 * `source` says where the student confirmed it: the plan bar or minor selector
 * (`plan_settings`, the default) or the advisor pane (`chat`, minor changes
 * only). Both reach the same backend use case; the source only labels it.
 */
export function confirmPlanChange(
  studentId: number,
  change: PlanChange,
  expectedProgressVersion: number,
  idempotencyKey: string,
  signal?: AbortSignal,
  source: PlanChangeChannel = 'plan_settings',
): Promise<PlanChangeOutcomeResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/plan/changes/confirm', {
    pathParams: { student_id: studentId },
    // The plan bar's requests stay as they always were; chat names its source.
    body:
      source === 'plan_settings'
        ? { change, expected_progress_version: expectedProgressVersion, idempotency_key: idempotencyKey }
        : { change, expected_progress_version: expectedProgressVersion, idempotency_key: idempotencyKey, source },
    signal,
  })
}

/** A new key for one confirmation (sending it again replays the same outcome). */
export function newIdempotencyKey(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`
}
