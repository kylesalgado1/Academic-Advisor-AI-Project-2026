/**
 * The truthful availability of the optional local AI advisor, at the top of the
 * advisor pane: available, switched off, or "AI advisor unavailable" with the
 * backend's reason (Ollama not installed, not running, not answering in time,
 * an error, or the chat model not installed) and what keeps working without it.
 */
import type { ReactElement } from 'react'
import type { AssistantStatusResponse } from '../../api/generated/contract.ts'
import { describeError } from '../common/describeError.ts'
import { BUTTON } from '../common/styles.ts'
import { STILL_WORKS } from './useAssistantStatus.ts'

interface AssistantStatusNoteProps {
  readonly prefix: string
  readonly status: AssistantStatusResponse | undefined
  readonly checking: boolean
  readonly error: unknown
  readonly onRecheck: () => void
}

export function AssistantStatusNote({ prefix, status, checking, error, onRecheck }: AssistantStatusNoteProps): ReactElement {
  const recheck = (
    <button type="button" className={BUTTON} aria-disabled={checking} onClick={onRecheck}>
      Check again
    </button>
  )
  if (status === undefined) {
    if (error !== null && !checking) {
      return (
        <div className="space-y-2 rounded-md border border-slate-300 bg-slate-50 p-3 text-sm text-slate-800">
          <p>
            <span className="font-semibold">The local AI model could not be checked:</span> {describeError(error).message}
          </p>
          <p>{STILL_WORKS}</p>
          {recheck}
        </div>
      )
    }
    return (
      <p className="text-sm text-slate-700">Checking whether the local AI model is available…</p>
    )
  }
  if (status.state === 'available') {
    return (
      <div className="rounded-md border border-emerald-700 bg-emerald-50 p-3 text-sm text-slate-900">
        <p>
          <span className="font-semibold text-emerald-900">Local AI model ready ({status.chat_model.name}).</span> It only words answers from the verified facts below and never changes anything.
        </p>
        <p className="mt-1 text-xs text-slate-700">{status.message}</p>
      </div>
    )
  }
  const unavailable = status.state === 'unavailable'
  const heading = unavailable ? 'AI advisor unavailable' : 'Local AI switched off'
  return (
    <section
      aria-labelledby={`${prefix}-ai-status`}
      className={`space-y-2 rounded-md border p-3 text-sm text-slate-900 ${unavailable ? 'border-amber-700 bg-amber-50' : 'border-slate-300 bg-slate-50'}`}
    >
      <h3 id={`${prefix}-ai-status`} className="font-semibold text-slate-950">
        {heading}
      </h3>
      <p>{status.message}</p>
      <p>{STILL_WORKS}</p>
      {unavailable && (
        <div className="flex flex-wrap items-center gap-3">
          {recheck}
          {checking && <span className="text-slate-700">Checking…</span>}
        </div>
      )}
    </section>
  )
}
