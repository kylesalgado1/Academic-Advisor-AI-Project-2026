/**
 * A course request typed in the advisor pane ("I completed CSC 15 and MATH 30"),
 * previewed and confirmed through the same course-command service as a roadmap
 * node, as one request.
 *
 * The proposal's action is previewed by the backend: every course is decided
 * exactly as its node would decide it, and nothing academic is written. The
 * student sees each course itemized with what would happen; only an explicit
 * "Confirm" applies the ready changes, all together or none. Cancelling, asking
 * something else, or leaving declines the preview's token. A confirmation
 * carries one idempotency key per preview, so a retry replays instead of
 * applying twice, and a stale or outdated preview is never retried as is. The
 * confirmed state goes into the roadmap cache at once (both views draw from
 * it), every student query is refetched, and the result is announced only
 * after the backend confirmed it; a failure says that nothing was saved.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { cancelChatCommands, confirmChatCommands, previewChatCommands } from '../../api/courseCommands.ts'
import type {
  BatchCommandRequest,
  CourseCommandBatchOutcomeResponse,
  CourseCommandBatchPreviewResponse,
} from '../../api/generated/contract.ts'
import { isApiError } from '../../api/http.ts'
import { newIdempotencyKey } from '../../api/plan.ts'
import { refreshStudent } from '../../state/queries.ts'
import { useAnnounce } from '../common/announcerContext.ts'
import { describeError } from '../common/describeError.ts'
import { needsNewPreview, storeCommandOutcome } from '../roadmap/useCourseCommand.ts'
import { describeStatusChanges } from '../status/statusTransitions.ts'

export interface ChatCourseRequest {
  readonly items: readonly BatchCommandRequest[]
  /** The roadmap version the request was read at; a newer one is refused as stale. */
  readonly expectedProgressVersion: number | null
}

export interface PendingChatAction {
  readonly request: ChatCourseRequest
  readonly preview: CourseCommandBatchPreviewResponse
  /** One key per preview, so a retried confirmation replays instead of applying twice. */
  readonly idempotencyKey: string
}

function joinCodes(codes: readonly string[]): string {
  if (codes.length <= 2) return codes.join(' and ')
  return `${codes.slice(0, -1).join(', ')}, and ${codes[codes.length - 1]}`
}

/** What a confirmed chat request did, in the same words as a node's change. */
export function describeChatOutcome(outcome: CourseCommandBatchOutcomeResponse): string {
  const completed = outcome.items.filter((item) => item.operation === 'mark_completed').map((item) => item.course_code)
  const planned = outcome.items.filter((item) => item.operation === 'record_planned').map((item) => item.course_code)
  const placed = outcome.items
    .filter((item) => item.operation === 'attach_placement_evidence')
    .map((item) => item.course_code)
  const sentences: string[] = []
  if (completed.length > 0) {
    sentences.push(
      `${joinCodes(completed)} ${completed.length > 1 ? 'are' : 'is'} now recorded as completed (self-reported, not a transcript record).`,
    )
  }
  if (planned.length > 0) {
    sentences.push(`${joinCodes(planned)} is now your planned starting course (not a completion).`)
  }
  if (placed.length > 0) {
    sentences.push(`A self-reported placement into ${joinCodes(placed)} is recorded (never credit; it needs verification).`)
  }
  const action = sentences.join(' ')
  if (outcome.replayed) return `${action} (This change had already been saved.)`
  const named = new Set(outcome.items.map((item) => item.course_id))
  const others = describeStatusChanges(outcome.status_changes.filter((change) => !named.has(change.course_id)))
  return others === null ? action : `${action} ${others}`
}

interface PreviewRequest {
  readonly request: ChatCourseRequest
  /** The number of the request; only the latest one may show its answer. */
  readonly number: number
}

export function useChatCourseAction(studentId: number) {
  const queryClient = useQueryClient()
  const announce = useAnnounce()
  const [pending, setPending] = useState<PendingChatAction | null>(null)
  const [outcome, setOutcome] = useState<CourseCommandBatchOutcomeResponse | null>(null)
  const numberRef = useRef(0)
  const previewingRef = useRef(false)
  const confirmingRef = useRef(false)
  const mountedRef = useRef(false)
  const latest = useRef<PendingChatAction | null>(null)
  useEffect(() => {
    latest.current = pending
  }, [pending])
  useEffect(() => {
    mountedRef.current = true
    return () => {
      // Leaving declines an unconfirmed preview; a confirmation on its way is left alone.
      mountedRef.current = false
      numberRef.current += 1
      const token = latest.current?.preview.confirmation?.token
      if (token !== undefined && !confirmingRef.current) void cancelChatCommands(studentId, token).catch(() => undefined)
    }
  }, [studentId])

  /** Tells the backend the student declined (best effort: an unused token also expires). */
  function decline(token: string | undefined): void {
    if (token !== undefined) void cancelChatCommands(studentId, token).catch(() => undefined)
  }

  const preview = useMutation({
    mutationFn: ({ request }: PreviewRequest) =>
      previewChatCommands(studentId, request.items, request.expectedProgressVersion),
    onSettled: () => {
      previewingRef.current = false
    },
    onSuccess: (result, { request, number }) => {
      if (!mountedRef.current || number !== numberRef.current) {
        // The student moved on before this answer arrived: never show it, and close it.
        decline(result.confirmation?.token)
        return
      }
      setPending({ request, preview: result, idempotencyKey: newIdempotencyKey('chat') })
    },
    onError: async (error) => {
      // The roadmap the request was read from is out of date: show the current one.
      if (isApiError(error) && error.code === 'stale_progress_version') await refreshStudent(queryClient, studentId)
    },
  })

  const confirm = useMutation({
    mutationFn: ({ preview: shown, idempotencyKey }: PendingChatAction) => {
      const confirmation = shown.confirmation
      if (confirmation === null || !shown.can_confirm) throw new Error('This preview cannot be confirmed.')
      return confirmChatCommands(studentId, {
        token: confirmation.token,
        progressVersion: confirmation.progress_version,
        consent: confirmation.consent,
        idempotencyKey,
      })
    },
    onSettled: () => {
      confirmingRef.current = false
    },
    onSuccess: (result) => {
      // The confirmed state shows at once in every view; the refetch brings the rest.
      storeCommandOutcome(queryClient, studentId, result)
      void refreshStudent(queryClient, studentId)
      announce(describeChatOutcome(result))
      if (!mountedRef.current) return
      setPending(null)
      setOutcome(result)
    },
    onError: async (error) => {
      if (needsNewPreview(error)) await refreshStudent(queryClient, studentId)
      // The pane that would show this failure is gone: say it in the live region instead.
      if (!mountedRef.current) announce(`The change was not saved. ${describeError(error).message}`)
    },
  })

  /** Previews a request (declining any earlier preview first); ignored while one is on its way. */
  function start(request: ChatCourseRequest): void {
    if (previewingRef.current || confirmingRef.current) return
    // The latest preview (this may run from a callback of an earlier render).
    decline(latest.current?.preview.confirmation?.token)
    latest.current = null
    setPending(null)
    setOutcome(null)
    confirm.reset()
    numberRef.current += 1
    previewingRef.current = true
    preview.mutate({ request, number: numberRef.current })
  }

  /** Replaces an unclear course of the request with the one the student chose, and previews again. */
  function choose(position: number, courseId: number): void {
    if (pending === null) return
    const items = pending.request.items.map((item, index) =>
      index + 1 === position ? { operation: item.operation, course: { course_id: courseId } } : item,
    )
    start({ items, expectedProgressVersion: pending.preview.progress_version })
  }

  /** Drops the preview (declining it) and any earlier result; nothing academic was written. */
  function cancel(): void {
    if (confirmingRef.current) return
    numberRef.current += 1
    previewingRef.current = false
    decline(latest.current?.preview.confirmation?.token)
    latest.current = null
    setPending(null)
    setOutcome(null)
    preview.reset()
    confirm.reset()
  }

  /** Applies the ready changes once (a retry resends the same key and token). */
  function apply(): void {
    if (pending === null || !pending.preview.can_confirm || confirmingRef.current) return
    confirmingRef.current = true
    confirm.mutate(pending)
  }

  /** Previews the same request again after the earlier preview became unusable. */
  function restart(): void {
    if (pending === null) return
    start({ items: pending.request.items, expectedProgressVersion: null })
  }

  return {
    pending,
    outcome,
    preview,
    confirm,
    /** A confirmation is on its way: the request cannot be cancelled or replaced now. */
    confirming: confirm.isPending,
    start,
    choose,
    cancel,
    apply,
    restart,
    /** The confirmation failed in a way only a new preview can fix. */
    outdated: needsNewPreview(confirm.error),
  }
}

export type ChatCourseAction = ReturnType<typeof useChatCourseAction>
