/**
 * The local AI advisor's availability, for the advisor pane.
 *
 * Asked only once the pane is open (the roadmap never waits for it), kept for
 * a minute, and asked again with "Check again" or when an answer shows that the
 * local model's state changed (for example Ollama stopped after the last check).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { getAssistantStatus } from '../../api/assistant.ts'
import type { AdvisorReplyResponse, AssistantStatusResponse } from '../../api/generated/contract.ts'
import { assistantStatusQuery, queryKeys } from '../../state/queries.ts'

export interface AssistantStatusState {
  /** The last known status (undefined until the first answer). */
  readonly status: AssistantStatusResponse | undefined
  readonly checking: boolean
  /** The status could not be read (the advisor itself may still answer). */
  readonly error: unknown
  /** Asks Ollama again now (ignored while a check is running); `onDone` gets the answer. */
  readonly recheck: (onDone?: (status: AssistantStatusResponse) => void) => void
}

export function useAssistantStatus(enabled: boolean): AssistantStatusState {
  const queryClient = useQueryClient()
  const query = useQuery({ ...assistantStatusQuery(), enabled })
  const fresh = useMutation({
    mutationFn: () => getAssistantStatus({ refresh: true }),
    onSuccess: (status) => queryClient.setQueryData(queryKeys.assistantStatus(), status),
  })
  const { isPending, mutate } = fresh
  const recheck = useCallback(
    (onDone?: (status: AssistantStatusResponse) => void) => {
      if (!isPending) mutate(undefined, onDone === undefined ? undefined : { onSuccess: onDone })
    },
    [isPending, mutate],
  )
  return {
    status: query.data,
    checking: query.isFetching || isPending,
    error: fresh.error ?? query.error,
    recheck,
  }
}

/** What an answer shows about the local model: it answered, it is missing or not running, or nothing. */
export function modelSeenIn(reply: AdvisorReplyResponse): 'answered' | 'unavailable' | null {
  const narrative = reply.explanation?.narrative_status ?? null
  const reading = reply.interpretation.model
  if (narrative === 'unavailable' || narrative === 'model_missing' || reading === 'unavailable' || reading === 'model_missing') {
    return 'unavailable'
  }
  if (narrative === 'checked' || reading === 'used' || reading === 'no_request') return 'answered'
  return null
}

/** Whether an answer contradicts the status on screen, so it should be checked again. */
export function contradicts(status: AssistantStatusResponse | undefined, reply: AdvisorReplyResponse): boolean {
  if (status === undefined || status.state === 'off') return false
  const seen = modelSeenIn(reply)
  return (seen === 'unavailable' && status.state === 'available') || (seen === 'answered' && status.state === 'unavailable')
}

/** What works without the local model (always true; see the backend's advisor contract). */
export const STILL_WORKS =
  'Still working without it: answers from your verified roadmap with official sources, catalog quotes found by keyword search, and simple requests such as “I completed CSC 15” or “Add a math minor”, each previewed before anything is saved. The roadmap, setup, and every course and plan change work as usual.'

/** The sentence announced after "Check again". */
export function describeStatus(status: AssistantStatusResponse): string {
  switch (status.state) {
    case 'available':
      return `Local AI model ready (${status.chat_model.name}).`
    case 'off':
      return 'The local AI model is switched off.'
    default:
      return status.message
  }
}

/** A short label for the pane's header once the status is known. */
export function statusLabel(status: AssistantStatusResponse | undefined): string | null {
  if (status === undefined) return null
  switch (status.state) {
    case 'available':
      return 'local AI ready'
    case 'off':
      return 'local AI off'
    default:
      return 'AI unavailable'
  }
}
