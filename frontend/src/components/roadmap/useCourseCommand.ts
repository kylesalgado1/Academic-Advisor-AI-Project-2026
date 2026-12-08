/**
 * The course-command workflow behind a roadmap node's actions, shared by
 * every roadmap view (and the same backend service chat will use).
 *
 * A change is previewed by the backend first (nothing is written). It is
 * applied only when the student confirms that preview, with the preview's
 * token, `progress_version`, exact consent, and one idempotency key per
 * preview: a retried confirmation replays instead of applying twice. A
 * preview that can no longer be used (the data changed, it expired, or it
 * was closed) is never retried as is; the student previews again.
 *
 * Asynchronous safety: only the latest preview request may show its answer
 * (an answer that arrives after the student moved on, or for an older
 * request, is declined at once so its token is never left open); a second
 * click never sends a second request; and a confirmation already on its way
 * is never cancelled by leaving the course: it completes, every view shows
 * the backend's confirmed state, and the result is announced.
 */
import { type QueryClient, useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import {
  cancelCourseCommand,
  confirmCourseCommand,
  type NodeCommand,
  previewCourseCommand,
} from '../../api/courseCommands.ts'
import type {
  CourseCommandOutcomeResponse,
  CourseCommandPreviewResponse,
  RoadmapResponse,
} from '../../api/generated/contract.ts'
import { isApiError } from '../../api/http.ts'
import { newIdempotencyKey } from '../../api/plan.ts'
import { queryKeys, refreshStudent } from '../../state/queries.ts'
import { useAnnounce } from '../common/announcerContext.ts'
import { describeError } from '../common/describeError.ts'
import { describeStatusChanges } from '../status/statusTransitions.ts'

export interface PendingCommand {
  readonly command: NodeCommand
  readonly preview: CourseCommandPreviewResponse
  /** One key per preview, so a retried confirmation replays instead of applying twice. */
  readonly idempotencyKey: string
}

/** Confirmation failures that need a new preview (nothing was applied by this attempt). */
const NEEDS_NEW_PREVIEW: ReadonlySet<string> = new Set([
  'stale_progress_version',
  'preview_outdated',
  'confirmation_expired',
  'confirmation_rejected',
  'confirmation_cancelled',
  'confirmation_already_used',
  'confirmation_not_found',
])

export function needsNewPreview(error: unknown): boolean {
  return isApiError(error) && (error.status === 409 || error.status === 404) && NEEDS_NEW_PREVIEW.has(error.code)
}

/**
 * What happened, for the live region: the change itself, then how the other
 * courses' statuses changed, in the same words for every source of a change.
 */
export function describeOutcome(outcome: CourseCommandOutcomeResponse): string {
  const action =
    outcome.operation === 'mark_completed'
      ? `${outcome.course_code} is now recorded as completed (self-reported, not a transcript record).`
      : outcome.operation === 'reverse_completion'
        ? `The completion of ${outcome.course_code} was undone; it stays in your history as retracted.`
        : `${outcome.course_code} was updated.`
  if (outcome.replayed) return `${action} (This change had already been saved.)`
  const others = describeStatusChanges(outcome.status_changes.filter((change) => change.course_id !== outcome.course_id))
  return others === null ? action : `${action} ${others}`
}

/** The fresh state every confirmation returns (a node's, or a chat request's). */
export type ConfirmedState = Pick<CourseCommandOutcomeResponse, 'progress_version' | 'progress' | 'roadmap' | 'courses'>

/**
 * Shows the state the backend confirmed at once, from the confirmation's own
 * answer (the roadmap graph, course states, and progress after the change),
 * before the refetch of every student query brings the rest. An answer older
 * than what is already on screen is ignored.
 */
export function storeCommandOutcome(
  queryClient: QueryClient,
  studentId: number,
  outcome: ConfirmedState,
): void {
  queryClient.setQueryData<RoadmapResponse>(queryKeys.roadmap(studentId), (cached) =>
    cached === undefined || cached.progress_version >= outcome.progress_version
      ? cached
      : {
          ...cached,
          progress_version: outcome.progress_version,
          progress: outcome.progress,
          roadmap: outcome.roadmap,
          courses: outcome.courses,
        },
  )
}

export interface CourseCommandOptions {
  /** Called after a confirmed change is applied and shown (not when the control is gone by then). */
  readonly onApplied?: (outcome: CourseCommandOutcomeResponse) => void
}

interface PreviewRequest {
  readonly command: NodeCommand
  /** The number of the request; only the latest one may show its answer. */
  readonly request: number
}

export function useCourseCommand(studentId: number, { onApplied }: CourseCommandOptions = {}) {
  const queryClient = useQueryClient()
  const announce = useAnnounce()
  const [pending, setPending] = useState<PendingCommand | null>(null)
  const requestRef = useRef(0)
  const previewingRef = useRef(false)
  const confirmingRef = useRef(false)
  const mountedRef = useRef(false)

  // Leaving with an unconfirmed preview (for example by choosing another course) declines it,
  // and an answer still on its way is declined when it arrives. A confirmation on its way is
  // left alone: cancelling it could race (and reject) the change the student confirmed.
  const latest = useRef<PendingCommand | null>(null)
  useEffect(() => {
    latest.current = pending
  }, [pending])
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      requestRef.current += 1
      const token = latest.current?.preview.confirmation?.token
      if (token !== undefined && !confirmingRef.current) void cancelCourseCommand(studentId, token).catch(() => undefined)
    }
  }, [studentId])

  /** Tells the backend the student declined (best effort: an unused token also expires). */
  function declineToken(token: string | undefined): void {
    if (token !== undefined) void cancelCourseCommand(studentId, token).catch(() => undefined)
  }

  const preview = useMutation({
    mutationFn: ({ command }: PreviewRequest) => previewCourseCommand(studentId, command),
    onMutate: () => {
      previewingRef.current = true
    },
    onSettled: () => {
      previewingRef.current = false
    },
    onSuccess: (result, { command, request }) => {
      if (!mountedRef.current || request !== requestRef.current) {
        // The student moved on before this answer arrived: never show it, and close it.
        declineToken(result.confirmation?.token)
        return
      }
      setPending({ command, preview: result, idempotencyKey: newIdempotencyKey('course') })
    },
    onError: async (error) => {
      // The roadmap the student was looking at is out of date: show the current one.
      if (isApiError(error) && error.code === 'stale_progress_version') await refreshStudent(queryClient, studentId)
    },
  })

  const confirm = useMutation({
    mutationFn: ({ preview: shown, idempotencyKey }: PendingCommand) => {
      const confirmation = shown.confirmation
      if (confirmation === null || !shown.can_confirm) {
        throw new Error('This preview cannot be confirmed.')
      }
      return confirmCourseCommand(studentId, {
        token: confirmation.token,
        progressVersion: confirmation.progress_version,
        consent: confirmation.consent,
        idempotencyKey,
      })
    },
    onMutate: () => {
      confirmingRef.current = true
    },
    onSettled: () => {
      confirmingRef.current = false
    },
    onSuccess: (outcome) => {
      // The confirmed state shows at once (every view animates from it); the refetch brings the rest.
      storeCommandOutcome(queryClient, studentId, outcome)
      void refreshStudent(queryClient, studentId)
      announce(describeOutcome(outcome))
      if (!mountedRef.current) return
      setPending(null)
      onApplied?.(outcome)
    },
    onError: async (error, sent) => {
      if (needsNewPreview(error)) await refreshStudent(queryClient, studentId)
      // The control that would show this failure is gone: say it in the live region instead.
      if (!mountedRef.current) {
        const code = sent.preview.decision?.course_code ?? 'the course'
        announce(`The change to ${code} was not saved. ${describeError(error).message}`)
      }
    },
  })

  /** Previews a change (declining any earlier preview first); a second click while one is on its way does nothing. */
  function start(command: NodeCommand): void {
    if (previewingRef.current || confirmingRef.current) return
    declineToken(pending?.preview.confirmation?.token)
    setPending(null)
    confirm.reset()
    requestRef.current += 1
    previewingRef.current = true
    preview.mutate({ command, request: requestRef.current })
  }

  /** Drops the preview; nothing academic was written. */
  function cancel(): void {
    if (confirmingRef.current) return
    requestRef.current += 1
    declineToken(pending?.preview.confirmation?.token)
    setPending(null)
    preview.reset()
    confirm.reset()
  }

  /** Applies the previewed change once (a retry resends the same key and token). */
  function apply(): void {
    if (pending === null || !pending.preview.can_confirm || confirmingRef.current) return
    confirmingRef.current = true
    confirm.mutate(pending)
  }

  /** Previews the same change again after the earlier preview became unusable. */
  function restart(): void {
    if (pending !== null) start(pending.command)
  }

  return {
    pending,
    preview,
    confirm,
    start,
    cancel,
    apply,
    restart,
    /** The confirmation failed in a way only a new preview can fix. */
    outdated: needsNewPreview(confirm.error),
  }
}

export type CourseCommandState = ReturnType<typeof useCourseCommand>
