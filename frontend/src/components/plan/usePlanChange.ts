/**
 * The previewed plan-change workflow (major, catalog year, optional minor),
 * shared by every control that changes the degree plan after onboarding.
 *
 * A change is previewed by the backend first (nothing is written), and
 * applied only when the student confirms that preview, with its
 * `progress_version` and one idempotency key per preview: a retried
 * confirmation replays instead of applying twice, and a stale preview is
 * refused (409 `stale_progress_version`) and previewed again. Nothing is
 * shown as changed before the backend confirms it: on any failure the
 * screen keeps the saved plan, because the backend rolled everything back.
 *
 * Only the latest preview request may show its answer: one that arrives
 * after the student cancelled, chose something else, or left is dropped
 * (a plan preview writes nothing, so there is nothing to decline). A change
 * being confirmed cannot be cancelled halfway; its outcome is always shown.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type {
  CourseNodeModel,
  PlanChangeChannel,
  PlanChangePreviewResponse,
  RoadmapResponse,
} from '../../api/generated/contract.ts'
import { hasErrorCode } from '../../api/http.ts'
import { confirmPlanChange, newIdempotencyKey, type PlanChange, previewPlanChange } from '../../api/plan.ts'
import { queryKeys, refreshStudent } from '../../state/queries.ts'
import { useAnnounce } from '../common/announcerContext.ts'
import { describeRoadmapChange } from './planSummary.ts'

export interface PendingPreview {
  readonly preview: PlanChangePreviewResponse
  /** One key per previewed change, so a retried confirmation replays instead of applying twice. */
  readonly idempotencyKey: string
}

/** The change in words, e.g. "Set your minor to Mathematics". */
export function describeChange(change: PlanChange, preview: PlanChangePreviewResponse): string {
  const proposed = preview.proposed_combined
  switch (change.kind) {
    case 'change_major':
      return `Change your major to ${proposed.major?.title ?? 'the selected program'}`
    case 'change_catalog_year':
      return `Change your catalog year to ${proposed.catalog_edition.label}`
    case 'add_minor':
    case 'change_minor':
      return `Set your minor to ${proposed.minor?.title ?? 'the selected program'}`
    case 'remove_minor':
      return 'Remove your minor'
  }
}

export interface PlanChangeOptions {
  /** Called after a confirmed change is applied and every view is refreshed. */
  readonly onApplied?: () => void
  /**
   * The progress version of the plan and records on screen. A preview made
   * for another version is outdated (the student's records or plan changed
   * since, for example a course completed in the roadmap): it cannot be
   * applied until it is previewed again. The backend refuses it anyway.
   */
  readonly currentVersion?: number | null
  /**
   * Where the student confirms it: the plan bar or minor selector, or the
   * advisor pane (`chat`, minor changes only). The same backend use case
   * either way; the source only labels the history entry.
   */
  readonly source?: PlanChangeChannel
}

interface PreviewRequest {
  readonly change: PlanChange
  /** The number of the request; only the latest one may show its answer. */
  readonly request: number
}

export function usePlanChange(
  studentId: number,
  { onApplied, currentVersion = null, source = 'plan_settings' }: PlanChangeOptions = {},
) {
  const queryClient = useQueryClient()
  const announce = useAnnounce()
  const [pending, setPending] = useState<PendingPreview | null>(null)
  const requestRef = useRef(0)
  const mountedRef = useRef(false)
  const confirmingRef = useRef(false)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      requestRef.current += 1
    }
  }, [])

  const preview = useMutation({
    mutationFn: ({ change }: PreviewRequest) => previewPlanChange(studentId, change),
    onSuccess: (result, { request }) => {
      // An answer for a preview the student already left behind is never shown.
      if (!mountedRef.current || request !== requestRef.current) return
      setPending({ preview: result, idempotencyKey: newIdempotencyKey('plan') })
    },
  })
  const confirm = useMutation({
    mutationFn: async ({ preview: shown, idempotencyKey }: PendingPreview) => {
      // The roadmap the preview was made for, to say what the change did to it
      // (a cached roadmap of another version would describe the wrong change).
      const cached = queryClient.getQueryData<RoadmapResponse>(queryKeys.roadmap(studentId))
      const before: readonly CourseNodeModel[] | null =
        cached !== undefined && cached.progress_version === shown.progress_version ? cached.roadmap.nodes : null
      const outcome = await confirmPlanChange(
        studentId,
        shown.change,
        shown.progress_version,
        idempotencyKey,
        undefined,
        source,
      )
      return { outcome, before }
    },
    onMutate: () => {
      confirmingRef.current = true
    },
    onSettled: () => {
      confirmingRef.current = false
    },
    onSuccess: async ({ outcome, before }, { preview: shown }) => {
      await refreshStudent(queryClient, studentId)
      const effect = describeRoadmapChange(before, outcome.roadmap.nodes)
      announce(`${describeChange(shown.change, shown)}: done. Your coursework is unchanged.${effect === null ? '' : ` ${effect}`}`)
      if (!mountedRef.current) return
      setPending(null)
      onApplied?.()
    },
  })

  /** Previews a change (discarding any earlier preview and any answer still on its way). */
  function start(change: PlanChange): void {
    if (confirmingRef.current) return
    confirm.reset()
    setPending(null)
    requestRef.current += 1
    preview.mutate({ change, request: requestRef.current })
  }

  /** Drops the preview; nothing was written. A change being confirmed is not dropped halfway. */
  function cancel(): void {
    if (confirmingRef.current) return
    requestRef.current += 1
    setPending(null)
    preview.reset()
    confirm.reset()
  }

  const outdated =
    pending !== null && currentVersion !== null && pending.preview.progress_version !== currentVersion

  /**
   * Applies the previewed change (a retry resends the same key). Never a
   * preview with a blocking conflict, an outdated one, or a second time while
   * a confirmation is on its way.
   */
  function apply(): void {
    if (pending === null || !pending.preview.can_apply || outdated || confirmingRef.current) return
    confirmingRef.current = true
    confirm.mutate(pending)
  }

  return {
    pending,
    preview,
    confirm,
    /** A confirmation is on its way: the change cannot be cancelled or replaced now. */
    confirming: confirm.isPending,
    start,
    cancel,
    apply,
    /** The preview was made for other records or another plan than those on screen now. */
    outdated,
    /** The backend refused the preview as stale: something changed since it was made. */
    stale: hasErrorCode(confirm.error, 409, 'stale_progress_version'),
  }
}

export type PlanChangeState = ReturnType<typeof usePlanChange>
