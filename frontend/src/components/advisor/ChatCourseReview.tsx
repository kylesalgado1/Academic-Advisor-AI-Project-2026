/**
 * The preview, confirmation, and result of a chat course request, inside the
 * advisor pane (identical in both roadmap views).
 *
 * Every course of the request is listed with what would happen to it, in
 * words (never color alone): saved, saved together with another course,
 * named twice, not included, not allowed, or "which course?" with the
 * candidates to choose from. Below come the changes on the roadmap and the
 * other courses a confirmation also records. Only "Confirm" saves anything;
 * the result is shown only after the backend confirmed it, and a failure says
 * that nothing was saved.
 */
import { type ReactElement, useEffect, useRef } from 'react'
import type { BatchItemModel, BatchItemStatus, StatusChangeModel } from '../../api/generated/contract.ts'
import { ErrorNotice } from '../common/Notices.tsx'
import { BUTTON, HINT, LINK_BUTTON, PRIMARY_BUTTON } from '../common/styles.ts'
import { STATUS_PRESENTATION } from '../status/statusPresentation.ts'
import { type ChatCourseAction, describeChatOutcome } from './useChatCourseAction.ts'

const ITEM_LABELS: Readonly<Record<BatchItemStatus, string>> = {
  ready: 'Will be saved',
  covered: 'Saved with another course',
  duplicate: 'Named twice',
  dependent: 'Not included',
  refused: 'Not allowed',
  unresolved: 'Which course?',
}

const ITEM_STYLES: Readonly<Record<BatchItemStatus, string>> = {
  ready: 'border-emerald-700 text-emerald-900',
  covered: 'border-emerald-700 text-emerald-900',
  duplicate: 'border-slate-500 text-slate-800',
  dependent: 'border-amber-700 text-amber-900',
  refused: 'border-red-700 text-red-800',
  unresolved: 'border-slate-500 text-slate-800',
}

function statusName(status: StatusChangeModel['before']): string {
  return status === null ? 'not on the roadmap' : STATUS_PRESENTATION[status].label
}

function itemCode(item: BatchItemModel): string {
  return item.decision?.course_code ?? item.resolution.course?.course_code ?? `Course ${item.position}`
}

function changesCount(count: number): string {
  return count === 1 ? 'Confirm 1 change' : `Confirm ${count} changes`
}

interface ChatCourseFeedbackProps {
  readonly chat: ChatCourseAction
  readonly prefix: string
  readonly onShowCourse: (courseId: number) => void
}

export function ChatCourseFeedback({ chat, prefix, onShowCourse }: ChatCourseFeedbackProps): ReactElement {
  const { pending, outcome, preview, confirm, confirming, outdated } = chat
  const reviewRef = useRef<HTMLHeadingElement>(null)
  const savedRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (pending !== null) reviewRef.current?.focus()
  }, [pending])
  useEffect(() => {
    if (outcome !== null) savedRef.current?.focus()
  }, [outcome])

  if (outcome !== null) {
    return (
      <section aria-labelledby={`${prefix}-chat-saved`} className="rounded-md border border-emerald-700 bg-emerald-50 p-3">
        <h4 id={`${prefix}-chat-saved`} ref={savedRef} tabIndex={-1} className="text-sm font-semibold text-emerald-900 focus:outline-none">
          Saved
        </h4>
        <p className="mt-1 text-sm text-slate-900">{describeChatOutcome(outcome)}</p>
        <p className={HINT}>
          Saved as self-reported planning data. Both roadmap views show it now; a completion can be undone from its course on the roadmap.
        </p>
      </section>
    )
  }
  return (
    <>
      {preview.isPending && (
        <p role="status" className="text-sm text-slate-700">
          Checking each course with the roadmap’s rules… Nothing is saved yet.
        </p>
      )}
      {preview.isError && (
        <ErrorNotice error={preview.error} title="The change could not be previewed">
          <p className="mt-1 text-sm text-slate-700">Nothing was saved.</p>
        </ErrorNotice>
      )}
      {pending !== null && (
        <section aria-labelledby={`${prefix}-chat-review`} className="space-y-3 rounded-md border border-slate-300 p-3">
          <h4 id={`${prefix}-chat-review`} ref={reviewRef} tabIndex={-1} className="text-sm font-semibold text-slate-950 focus:outline-none">
            Review before saving
          </h4>
          <p className="text-sm text-slate-800">
            Nothing is saved until you confirm. Each course is checked exactly as its roadmap node checks it.
          </p>
          <ol aria-label="Courses in this request" className="space-y-2">
            {pending.preview.items.map((item) => (
              <li key={item.position} className="text-sm text-slate-800">
                <span className={`mr-2 inline-block rounded border px-1.5 py-0.5 text-xs font-semibold ${ITEM_STYLES[item.status]}`}>
                  {ITEM_LABELS[item.status]}
                </span>
                <span className="font-medium">{itemCode(item)}</span>
                {item.resolution.course !== null && item.resolution.course.titles.length > 0 && (
                  <span> {item.resolution.course.titles[0]}</span>
                )}
                <span className="mt-0.5 block">{item.message}</span>
                {item.status === 'ready' && item.decision !== null && (
                  <span className="mt-0.5 block text-xs text-slate-600">{item.decision.claim_label}</span>
                )}
                {item.status === 'unresolved' && item.resolution.candidates.length > 0 && (
                  <span role="group" aria-label={`Courses you may mean (${item.position})`} className="mt-1 flex flex-wrap gap-2">
                    {item.resolution.candidates.map((candidate) => (
                      <button
                        key={candidate.course_id}
                        type="button"
                        className={BUTTON}
                        aria-disabled={confirming || preview.isPending}
                        onClick={() => chat.choose(item.position, candidate.course_id)}
                      >
                        Use {candidate.course_code}
                        {candidate.status !== null && ` (${STATUS_PRESENTATION[candidate.status].label})`}
                      </button>
                    ))}
                  </span>
                )}
                {item.decision !== null && item.decision.status !== null && (
                  <button type="button" className={`${LINK_BUTTON} mt-0.5 block`} onClick={() => onShowCourse(item.decision?.course_id ?? 0)}>
                    Show {item.decision.course_code} on the roadmap
                  </button>
                )}
              </li>
            ))}
          </ol>
          {pending.preview.status_changes.length > 0 && (
            <section aria-labelledby={`${prefix}-chat-effects`}>
              <h5 id={`${prefix}-chat-effects`} className="text-sm font-semibold text-slate-900">
                What changes on your roadmap if you confirm
              </h5>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-slate-800">
                {pending.preview.status_changes.map((change) => (
                  <li key={change.course_id}>
                    {change.course_code}: from “{statusName(change.before)}” to “{statusName(change.after)}”
                  </li>
                ))}
              </ul>
            </section>
          )}
          {pending.preview.requires_consent && (
            <p className="text-sm text-slate-800">
              Confirming also records the same-term corequisites listed above, together with the course they belong to.
            </p>
          )}
          {pending.preview.can_confirm ? (
            <div className="flex flex-wrap gap-2">
              <button type="button" className={PRIMARY_BUTTON} aria-disabled={confirming || outdated} onClick={chat.apply}>
                {confirming
                  ? 'Saving…'
                  : changesCount(pending.preview.items.filter((item) => item.included).length)}
              </button>
              <button type="button" className={BUTTON} aria-disabled={confirming} onClick={chat.cancel}>
                Cancel
              </button>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-sm text-slate-800">Nothing in this request can be saved from chat.</p>
              <button type="button" className={BUTTON} onClick={chat.cancel}>
                Close
              </button>
            </div>
          )}
        </section>
      )}
      {confirm.isError && (
        <ErrorNotice
          error={confirm.error}
          title="Nothing was saved"
          onRetry={outdated ? chat.restart : undefined}
        >
          <p className="mt-1 text-sm text-slate-700">
            {outdated
              ? 'Your roadmap changed since this preview, or the preview was closed. Try again to see an updated preview.'
              : 'Your roadmap is unchanged. You can confirm again; a repeated confirmation is never saved twice.'}
          </p>
        </ErrorNotice>
      )}
    </>
  )
}
