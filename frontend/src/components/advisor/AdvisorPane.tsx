/**
 * The compact, optional advisor pane beside the roadmap (both views).
 *
 * It asks the backend advisor, which answers from the verified roadmap first:
 * "Verified facts" (deterministic checks, with official sources), "Not verified"
 * (open questions), and "Catalog quotes" (retrieved official text). The local
 * model's wording appears only when the backend checked every statement against
 * those facts; otherwise a note says why (for example Ollama is not running).
 *
 * A request ("I completed CSC 15 and MATH 30", "I am starting at MATH 31",
 * "Add a math minor") comes back as a validated proposal, never applied by
 * itself. Its action is previewed at once through the same services as the
 * roadmap: course changes through the course-command service a node uses,
 * minor changes through the plan-change preview the minor selector uses. The
 * student reviews every course itemized and saves only with an explicit
 * "Confirm"; the confirmed state then shows in both roadmap views and under
 * "Latest roadmap update", exactly as a node's change does. Experience and
 * transfer or exam credit are never recorded from chat (the history form is
 * offered instead).
 *
 * Once opened, the pane first says truthfully whether the local AI model can be
 * used ("AI advisor unavailable" with the reason, and what keeps working
 * without it); the roadmap never waits for that check.
 */
import { useMutation } from '@tanstack/react-query'
import { type FormEvent, type ReactElement, type RefObject, useEffect, useId, useRef, useState } from 'react'
import { sendAdvisorMessage } from '../../api/advisor.ts'
import type {
  AdvisorFactModel,
  AdvisorReplyResponse,
  BatchCommandRequest,
  ChatCourseModel,
  CourseOperation,
  DisplayStatus,
  ExplanationModel,
  IntentKind,
  ProposalCourseModel,
  ProposalModel,
  ProposalStatus,
} from '../../api/generated/contract.ts'
import { useAnnounce } from '../common/announcerContext.ts'
import { ErrorNotice } from '../common/Notices.tsx'
import { BUTTON, CARD, HINT, INPUT, LABEL, LINK_BUTTON, PRIMARY_BUTTON } from '../common/styles.ts'
import { PlanChangeFeedback } from '../plan/PlanChangeReview.tsx'
import { type PlanChangeState, usePlanChange } from '../plan/usePlanChange.ts'
import { EditHistoryButton } from '../roadmap/EditHistoryButton.tsx'
import { AssistantStatusNote } from './AssistantStatusNote.tsx'
import { ChatCourseFeedback } from './ChatCourseReview.tsx'
import { contradicts, describeStatus, statusLabel, useAssistantStatus } from './useAssistantStatus.ts'
import { type ChatCourseAction, useChatCourseAction } from './useChatCourseAction.ts'

/** The selected roadmap course, for suggested questions. */
export interface AdvisorCourse {
  readonly courseId: number
  readonly code: string
  readonly status: DisplayStatus
}

interface AdvisorPaneProps {
  readonly studentId: number
  readonly course: AdvisorCourse | null
  /** Selects a course in the roadmap and opens its details. */
  readonly onShowCourse: (courseId: number) => void
  /** Course ids on the roadmap by code. */
  readonly courseIds: ReadonlyMap<string, number>
  /** The progress version of the roadmap on screen (a preview of another one is outdated). */
  readonly progressVersion: number
}

interface Question {
  readonly message: string
  readonly courseId: number | null
}

const MAX_LENGTH = 500

const PROPOSAL_LABELS: Record<ProposalStatus, string> = {
  ready: 'Ready to confirm',
  tentative: 'Tentative: rules pending review',
  needs_clarification: 'Needs clarification',
  refused: 'Not allowed',
  form_required: 'Use your academic history',
}

const PROPOSAL_STYLES: Record<ProposalStatus, string> = {
  ready: 'border-emerald-700 text-emerald-900',
  tentative: 'border-amber-700 text-amber-900',
  needs_clarification: 'border-slate-500 text-slate-800',
  refused: 'border-red-700 text-red-800',
  form_required: 'border-slate-500 text-slate-800',
}

/** The course operation of each course request (what a chosen candidate is previewed as). */
const COURSE_OPERATIONS: Partial<Record<IntentKind, CourseOperation>> = {
  mark_completed: 'mark_completed',
  record_planned: 'record_planned',
  record_placement: 'attach_placement_evidence',
}

/** A course of a chat action as the batch preview takes it (an id, else the code or title). */
function courseReference(course: ChatCourseModel): BatchCommandRequest['course'] {
  if (course.course_id !== null) return { course_id: course.course_id }
  if (course.code !== null) return { code: course.code }
  return { title: course.title }
}

function courseQuestion(course: AdvisorCourse): string {
  switch (course.status) {
    case 'locked':
      return `Why is ${course.code} locked?`
    case 'needs_review':
      return `Why does ${course.code} need verification?`
    case 'available':
      return `Can I take ${course.code}?`
    default:
      return `Does ${course.code} count toward my plan?`
  }
}

function SourceLinks({ sources, prefix }: { readonly sources: readonly string[]; readonly prefix: string }): ReactElement {
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-baseline">
      <span className="sr-only">Sources:</span>
      {sources.map((key) => (
        <a
          key={key}
          href={`#${prefix}-${key}`}
          className="rounded border border-slate-300 px-1 font-mono text-xs text-blue-800 underline-offset-2 hover:underline"
        >
          {key}
        </a>
      ))}
    </span>
  )
}

function FactList({ facts, prefix }: { readonly facts: readonly AdvisorFactModel[]; readonly prefix: string }): ReactElement {
  return (
    <ol className="space-y-2">
      {facts.map((fact) => (
        <li key={fact.key} id={`${prefix}-${fact.key}`} className="text-sm text-slate-800">
          <span className="mr-1 font-mono text-xs font-semibold text-slate-600">{fact.key}</span>
          {fact.text}
          {fact.citations.length > 0 && (
            <span className="mt-0.5 block text-xs text-slate-600">
              {fact.citations.map((citation, index) => (
                <span key={citation.source_citation_id}>
                  {index > 0 && ' · '}
                  <a href={citation.url} target="_blank" rel="noopener noreferrer" className="text-blue-800 underline underline-offset-2">
                    Official source
                    {citation.stated_catalog_edition !== null && ` (${citation.stated_catalog_edition})`}
                    <span className="sr-only"> (opens in a new tab)</span>
                  </a>
                </span>
              ))}
            </span>
          )}
        </li>
      ))}
    </ol>
  )
}

function ExplanationView({ explanation, prefix, headingRef, message }: {
  readonly explanation: ExplanationModel
  readonly prefix: string
  readonly headingRef: RefObject<HTMLHeadingElement | null>
  readonly message: string
}): ReactElement {
  const checked = explanation.narrative_status === 'checked'
  return (
    <article aria-labelledby={`${prefix}-heading`} className="space-y-3">
      <h3 id={`${prefix}-heading`} ref={headingRef} tabIndex={-1} className="text-base font-semibold text-slate-950 focus:outline-none">
        Answer to “{message}”
      </h3>
      <p className="text-sm text-slate-900">
        <span className="font-semibold">Verified:</span> {explanation.answer || 'Nothing about this could be verified.'}
      </p>
      {checked ? (
        <section aria-labelledby={`${prefix}-narrative`} className="rounded-md border border-slate-200 bg-slate-50 p-3">
          <h4 id={`${prefix}-narrative`} className="text-sm font-semibold text-slate-900">
            Explanation by the local model{explanation.model !== null && ` (${explanation.model})`}
          </h4>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-800">
            {explanation.narrative.map((statement, index) => (
              // Statements have no id; their order is the model's and never changes.
              // eslint-disable-next-line react/no-array-index-key
              <li key={index}>
                {statement.text}
                <SourceLinks sources={statement.sources} prefix={prefix} />
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-slate-600">{explanation.narrative_message}</p>
        </section>
      ) : (
        <p role="note" className="rounded-md border border-slate-200 bg-slate-50 p-2 text-sm text-slate-700">
          {explanation.narrative_message}
        </p>
      )}
      {explanation.facts.length > 0 && (
        <section aria-labelledby={`${prefix}-facts`}>
          <h4 id={`${prefix}-facts`} className="text-sm font-semibold text-slate-900">
            Verified facts
          </h4>
          <FactList facts={explanation.facts} prefix={prefix} />
        </section>
      )}
      {explanation.open_questions.length > 0 && (
        <section aria-labelledby={`${prefix}-open`}>
          <h4 id={`${prefix}-open`} className="text-sm font-semibold text-slate-900">
            Not verified
          </h4>
          <ul className="space-y-1">
            {explanation.open_questions.map((item) => (
              <li key={item.key} id={`${prefix}-${item.key}`} className="text-sm text-slate-800">
                <span className="mr-1 font-mono text-xs font-semibold text-slate-600">{item.key}</span>
                {item.text}
              </li>
            ))}
          </ul>
        </section>
      )}
      {explanation.sources.length > 0 ? (
        <section aria-labelledby={`${prefix}-sources`}>
          <h4 id={`${prefix}-sources`} className="text-sm font-semibold text-slate-900">
            Catalog quotes
          </h4>
          <ol className="space-y-2">
            {explanation.sources.map((source) => (
              <li key={source.key} id={`${prefix}-${source.key}`} className="text-sm text-slate-800">
                <span className="mr-1 font-mono text-xs font-semibold text-slate-600">{source.key}</span>
                <span className="font-medium">{source.citation.heading_path.join(' › ')}</span>
                <blockquote className="mt-1 border-l-2 border-slate-300 pl-2 text-slate-700">“{source.citation.quote}”</blockquote>
                <a href={source.citation.url} target="_blank" rel="noopener noreferrer" className="text-xs text-blue-800 underline underline-offset-2">
                  {source.citation.stated_catalog_edition}, retrieved {source.citation.retrieved_at.slice(0, 10)}
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
              </li>
            ))}
          </ol>
        </section>
      ) : (
        explanation.retrieval !== null && (
          <p className={HINT}>
            No catalog quotes: {explanation.retrieval.unanswered ?? describeRetrieval(explanation.retrieval.status)}
          </p>
        )
      )}
      <details className="text-xs text-slate-600">
        <summary className="cursor-pointer">About these answers</summary>
        <ul className="mt-1 list-disc space-y-1 pl-5">
          {explanation.notices.map((notice) => (
            <li key={notice.code}>{notice.text}</li>
          ))}
        </ul>
      </details>
    </article>
  )
}

function describeRetrieval(status: string): string {
  switch (status) {
    case 'index_empty':
      return 'the catalog text index has not been built yet.'
    case 'edition_not_indexed':
      return 'your catalog year is not in the text index.'
    case 'index_unavailable':
      return 'the catalog text index cannot be read right now.'
    default:
      return 'no indexed catalog text answers this question.'
  }
}

function CourseLine({
  course,
  onShow,
  onUse,
}: {
  readonly course: ProposalCourseModel
  readonly onShow: (courseId: number) => void
  /** Previews the request with this course (a candidate the student chooses). */
  readonly onUse?: (courseId: number) => void
}): ReactElement {
  return (
    <li className="flex flex-wrap items-center gap-x-2 text-sm text-slate-800">
      <span className="font-medium">{course.course_code}</span>
      {course.title !== null && <span>{course.title}</span>}
      {course.status_label !== null && <span className="text-slate-600">({course.status_label})</span>}
      {onUse !== undefined && (
        <button type="button" className={BUTTON} onClick={() => onUse(course.course_id)}>
          Use {course.course_code}
        </button>
      )}
      {course.status !== null && (
        <button type="button" className={LINK_BUTTON} onClick={() => onShow(course.course_id)}>
          Show {course.course_code} on the roadmap
        </button>
      )}
    </li>
  )
}

interface ProposalActions {
  readonly studentId: number
  readonly chat: ChatCourseAction
  readonly plan: PlanChangeState
  readonly planSaved: boolean
}

function ProposalView({ proposal, prefix, headingRef, onShowCourse, actions }: {
  readonly proposal: ProposalModel
  readonly prefix: string
  readonly headingRef: RefObject<HTMLHeadingElement | null>
  readonly onShowCourse: (courseId: number) => void
  readonly actions: ProposalActions
}): ReactElement {
  const { chat, plan, planSaved, studentId } = actions
  const action = proposal.action
  const operation = COURSE_OPERATIONS[proposal.intent.kind]
  const choose =
    operation === undefined
      ? undefined
      : (courseId: number) =>
          chat.start({
            items: [{ operation, course: { course_id: courseId } }],
            expectedProgressVersion: proposal.progress_version,
          })
  return (
    <article aria-labelledby={`${prefix}-heading`} className="space-y-3">
      <h3 id={`${prefix}-heading`} ref={headingRef} tabIndex={-1} className="text-base font-semibold text-slate-950 focus:outline-none">
        Proposed change (not applied)
      </h3>
      <p className="text-sm text-slate-900">
        <span className={`mr-2 inline-block rounded border px-1.5 py-0.5 text-xs font-semibold ${PROPOSAL_STYLES[proposal.status]}`}>
          {PROPOSAL_LABELS[proposal.status]}
        </span>
        {proposal.summary}
      </p>
      <p className="text-sm text-slate-800">{proposal.message}</p>
      {proposal.intent.interpreted_by === 'model' && (
        <p className={HINT}>The local model read this request; check that it matches what you meant.</p>
      )}
      {proposal.course !== null && (
        <ul>
          <CourseLine course={proposal.course} onShow={onShowCourse} />
        </ul>
      )}
      {proposal.candidates.length > 0 && (
        <section aria-labelledby={`${prefix}-candidates`}>
          <h4 id={`${prefix}-candidates`} className="text-sm font-semibold text-slate-900">
            Did you mean
          </h4>
          <ul className="space-y-1">
            {proposal.candidates.map((candidate) => (
              <CourseLine key={candidate.course_id} course={candidate} onShow={onShowCourse} onUse={choose} />
            ))}
          </ul>
        </section>
      )}
      {proposal.items.length > 1 && action === null && (
        <ul aria-label="Courses in this request" className="space-y-1">
          {proposal.items.map((item) => (
            <li key={item.position} className="text-sm text-slate-800">
              <span className="font-medium">{item.reference}</span>: {PROPOSAL_LABELS[item.status]}. {item.message}
            </li>
          ))}
        </ul>
      )}
      {proposal.effects.length > 0 && (
        <section aria-labelledby={`${prefix}-effects`}>
          <h4 id={`${prefix}-effects`} className="text-sm font-semibold text-slate-900">
            If you confirm it
          </h4>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-800">
            {proposal.effects.map((effect) => (
              <li key={effect}>{effect}</li>
            ))}
          </ul>
        </section>
      )}
      {(proposal.facts.length > 0 || proposal.open_questions.length > 0) && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium text-slate-900">Verified facts behind this check</summary>
          <div className="mt-2 space-y-2">
            <FactList facts={proposal.facts} prefix={prefix} />
            {proposal.open_questions.length > 0 && (
              <ul className="space-y-1">
                {proposal.open_questions.map((item) => (
                  <li key={item.key} className="text-sm text-slate-800">
                    <span className="font-semibold">Not verified:</span> {item.text}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </details>
      )}
      {operation !== undefined && <ChatCourseFeedback chat={chat} prefix={prefix} onShowCourse={onShowCourse} />}
      {action?.kind === 'plan_change' &&
        (planSaved ? (
          <section aria-labelledby={`${prefix}-plan-saved`} className="rounded-md border border-emerald-700 bg-emerald-50 p-3">
            <h4 id={`${prefix}-plan-saved`} className="text-sm font-semibold text-emerald-900">
              Saved
            </h4>
            <p className="mt-1 text-sm text-slate-900">
              {proposal.summary} Your coursework is unchanged; both roadmap views show the new plan.
            </p>
          </section>
        ) : (
          <PlanChangeFeedback change={plan} headingLevel="h4" />
        ))}
      {proposal.status === 'form_required' && (
        <EditHistoryButton studentId={studentId} label="Open your academic history" />
      )}
      <p className={HINT}>
        {action !== null
          ? 'Nothing is saved until you confirm the change yourself. You can also make it on the roadmap, in the plan bar, or under “Edit starting point & history”.'
          : 'Nothing has been changed. Changes are made only when you confirm them yourself: use the course’s actions on the roadmap, the plan bar for majors and minors, or “Edit starting point & history”.'}
      </p>
    </article>
  )
}

function ReplyView({ reply, prefix, headingRef, onShowCourse, actions }: {
  readonly reply: AdvisorReplyResponse
  readonly prefix: string
  readonly headingRef: RefObject<HTMLHeadingElement | null>
  readonly onShowCourse: (courseId: number) => void
  readonly actions: ProposalActions
}): ReactElement | null {
  const note = reply.interpretation.note
  return (
    <>
      {note !== null && (
        <p role="note" className="rounded-md border border-slate-200 bg-slate-50 p-2 text-sm text-slate-700">
          {note}
        </p>
      )}
      {reply.explanation !== null && (
        <ExplanationView explanation={reply.explanation} prefix={prefix} headingRef={headingRef} message={reply.message} />
      )}
      {reply.proposal !== null && (
        <ProposalView
          proposal={reply.proposal}
          prefix={prefix}
          headingRef={headingRef}
          onShowCourse={onShowCourse}
          actions={actions}
        />
      )}
    </>
  )
}

function summarize(reply: AdvisorReplyResponse): string {
  if (reply.proposal !== null) return `Advisor proposal ready: ${PROPOSAL_LABELS[reply.proposal.status]}. Nothing was changed.`
  const explanation = reply.explanation
  if (explanation === null) return 'Advisor answer ready.'
  return `Advisor answer ready: ${explanation.facts.length} verified facts, ${explanation.open_questions.length} not verified.`
}

export function AdvisorPane({ studentId, course, onShowCourse, courseIds, progressVersion }: AdvisorPaneProps): ReactElement {
  const id = useId()
  const prefix = `advisor${id.replace(/[^a-zA-Z0-9]/g, '')}`
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [asked, setAsked] = useState<Question | null>(null)
  const [planSaved, setPlanSaved] = useState(false)
  const announce = useAnnounce()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const chat = useChatCourseAction(studentId)
  const plan = usePlanChange(studentId, {
    currentVersion: progressVersion,
    source: 'chat',
    onApplied: () => setPlanSaved(true),
  })
  const busy = chat.confirming || plan.confirming
  const ai = useAssistantStatus(open)
  const { status: aiStatus, recheck: recheckAi } = ai
  const aiLabel = statusLabel(aiStatus)
  const checkedReply = useRef<AdvisorReplyResponse | null>(null)
  const ask = useMutation({
    mutationFn: (question: Question) => sendAdvisorMessage(studentId, question.message, question.courseId),
  })

  /** Previews a proposal's action with the roadmap's own services (nothing is saved). */
  const begin = (reply: AdvisorReplyResponse): void => {
    const proposal = reply.proposal
    const action = proposal?.action ?? null
    if (proposal === null || action === null) return
    if (action.kind === 'course_commands' && action.operation !== null) {
      const operation = action.operation
      chat.start({
        items: action.courses.map((item) => ({ operation, course: courseReference(item) })),
        expectedProgressVersion: proposal.progress_version,
      })
    } else if (action.kind === 'plan_change' && action.change !== null) {
      plan.start(action.change)
    }
  }
  const reply = ask.data
  useEffect(() => {
    if (reply === undefined) return
    // A proposal with an action is previewed at once: its review takes the focus
    // when it appears (or its failure is announced), whichever answer comes first.
    if ((reply.proposal?.action ?? null) === null) headingRef.current?.focus()
    announce(summarize(reply))
  }, [reply, announce])
  useEffect(() => {
    // An answer that shows the model's state changed since the last check
    // (for example Ollama stopped) refreshes the status once.
    if (reply === undefined || checkedReply.current === reply) return
    checkedReply.current = reply
    if (contradicts(aiStatus, reply)) recheckAi()
  }, [reply, aiStatus, recheckAi])
  const checkAgain = (): void => recheckAi((status) => announce(describeStatus(status)))

  const send = (question: Question): void => {
    const message = question.message.trim()
    if (message === '' || ask.isPending || busy) return
    // A new message replaces the previous proposal: its preview is declined, never saved.
    chat.cancel()
    plan.cancel()
    setPlanSaved(false)
    const next = { message, courseId: question.courseId }
    setAsked(next)
    ask.mutate(next, { onSuccess: begin })
  }
  const onSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault()
    // A code typed in the message names its course; the selection is only a hint.
    send({ message: text, courseId: null })
  }
  const suggestions: Question[] = []
  if (course !== null) suggestions.push({ message: courseQuestion(course), courseId: course.courseId })
  suggestions.push({ message: 'What changes if I switch my major?', courseId: null })
  suggestions.push({ message: 'Which minors can I add?', courseId: null })

  return (
    <section aria-labelledby={`${prefix}-title`} className={CARD}>
      <h2 id={`${prefix}-title`} className="text-lg font-semibold text-slate-950">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${prefix}-body`}
          className="flex w-full items-center justify-between gap-2 rounded-sm text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-700"
          onClick={() => setOpen((value) => !value)}
        >
          <span>
            Advisor <span className="text-sm font-normal text-slate-600">(optional)</span>
            {aiLabel !== null && (
              <>
                {' '}
                <span className="text-sm font-normal text-slate-600">· {aiLabel}</span>
              </>
            )}
          </span>
          <span aria-hidden="true" className="text-sm text-slate-600">
            {open ? '▲' : '▼'}
          </span>
        </button>
      </h2>
      <div id={`${prefix}-body`} hidden={!open} className="mt-3 space-y-3">
        {open && (
          <AssistantStatusNote prefix={prefix} status={aiStatus} checking={ai.checking} error={ai.error} onRecheck={checkAgain} />
        )}
        <p className={HINT}>
          Answers start from your verified roadmap: prerequisite checks, the degree audit, and published catalog rules. A local model, when installed, only words them, and it never changes anything.
        </p>
        <div role="group" aria-label="Suggested questions" className="flex flex-wrap gap-2">
          {suggestions.map((suggestion) => (
            <button
              key={suggestion.message}
              type="button"
              className={BUTTON}
              aria-disabled={ask.isPending}
              onClick={() => {
                setText(suggestion.message)
                send(suggestion)
              }}
            >
              {suggestion.message}
            </button>
          ))}
        </div>
        <form onSubmit={onSubmit} className="space-y-2" noValidate>
          <label htmlFor={`${prefix}-message`} className={LABEL}>
            Ask a question or describe a change
          </label>
          <textarea
            id={`${prefix}-message`}
            className={INPUT}
            rows={2}
            maxLength={MAX_LENGTH}
            value={text}
            aria-describedby={`${prefix}-examples`}
            onChange={(event) => setText(event.target.value)}
          />
          <p id={`${prefix}-examples`} className={HINT}>
            For example “Why is {course?.code ?? 'CSC 130'} locked?”, “I completed CSC 15 and MATH 30”, “I am starting at MATH 31”, “I have Python experience”, or “Add a math minor”. A change is saved only after you confirm its preview.
          </p>
          <button type="submit" className={PRIMARY_BUTTON} aria-disabled={ask.isPending || busy || text.trim() === ''}>
            Ask
          </button>
        </form>
        {ask.isPending && (
          <p role="status" className="text-sm text-slate-700">
            {aiStatus === undefined || aiStatus.state === 'available'
              ? 'Checking your roadmap… If a local model is installed, its wording can take up to a minute.'
              : 'Checking your roadmap…'}
          </p>
        )}
        {ask.isError && (
          <ErrorNotice
            error={ask.error}
            title="The advisor could not answer"
            onRetry={asked === null ? undefined : () => send(asked)}
            retrying={ask.isPending}
          />
        )}
        {reply !== undefined && !ask.isPending && (
          <ReplyView
            reply={reply}
            prefix={prefix}
            headingRef={headingRef}
            onShowCourse={(courseId) => {
              if ([...courseIds.values()].includes(courseId)) onShowCourse(courseId)
            }}
            actions={{ studentId, chat, plan, planSaved }}
          />
        )}
      </div>
    </section>
  )
}
