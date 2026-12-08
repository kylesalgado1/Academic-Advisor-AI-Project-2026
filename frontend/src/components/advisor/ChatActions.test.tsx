import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { CourseCommandBatchConfirmRequest, PlanChangeConfirmRequest } from '../../api/generated/contract.ts'
import { errorResponse, fakeApi } from '../../test/api.ts'
import {
  ADVISOR,
  BATCH_CANCEL,
  BATCH_CONFIRM,
  BATCH_PREVIEW,
  CHAT_STUDENT,
  CHAT_URL,
  chatWorld,
  PLAN_CONFIRM,
  PLAN_PREVIEW,
  previewedIds,
} from '../../test/chat.ts'
import { fixtures } from '../../test/fixtures.ts'
import { jsonResponse } from '../../test/http.ts'
import { renderApp } from '../../test/render.tsx'

type User = ReturnType<typeof userEvent.setup>

async function region(mode: 'rectangle' | 'circle'): Promise<HTMLElement> {
  return screen.findByRole('region', { name: new RegExp(`Roadmap \\(${mode} view\\)`) })
}

/** Course codes by id, over every roadmap the chat student goes through. */
const CODES = new Map(
  [fixtures.chatRoadmap(), fixtures.chatRoadmapAfter(), fixtures.chatRoadmapMinor()].flatMap((roadmap) =>
    roadmap.roadmap.nodes.map((node) => [String(node.course_id), node.course_code] as const),
  ),
)

/** Each course card's status, by course code. */
function statuses(area: HTMLElement): Record<string, string | undefined> {
  return Object.fromEntries(
    within(area)
      .getAllByRole('button')
      .filter((button) => button.hasAttribute('data-course-card'))
      .map((button) => [CODES.get(button.dataset.courseCard ?? '') ?? '', button.dataset.status]),
  )
}

async function openAdvisor(user: User): Promise<HTMLElement> {
  await user.click(await screen.findByRole('button', { name: /^Advisor/ }))
  return screen.getByRole('region', { name: /^Advisor/ })
}

async function ask(user: User, pane: HTMLElement, message: string): Promise<void> {
  const box = within(pane).getByRole('textbox', { name: 'Ask a question or describe a change' })
  await user.clear(box)
  await user.type(box, message)
  await user.click(within(pane).getByRole('button', { name: 'Ask' }))
}

function courseId(code: string): number {
  const node = fixtures.chatRoadmap().roadmap.nodes.find((item) => item.course_code === code)
  if (node === undefined) throw new Error(`${code} is missing from the chat roadmap fixture`)
  return node.course_id
}

function writes(api: ReturnType<typeof fakeApi>): string[] {
  return api.calls.filter((call) => call.method !== 'GET').map((call) => `${call.method} ${call.path}`)
}

describe('Chat-driven course and minor changes (SYNTHETIC chat student)', () => {
  it('previews several courses itemized, saves them only on confirmation, and updates both views', async () => {
    const user = userEvent.setup()
    const api = fakeApi(chatWorld().routes)
    renderApp(`${CHAT_URL}&view=circle`)
    const circle = await region('circle')
    expect(statuses(circle)).toMatchObject({ 'SYNC 20': 'available', 'SYNG 2': 'available', 'SYNC 30': 'locked' })
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I completed SYNC 20 and SYNG 2')

    const review = await within(pane).findByRole('region', { name: 'Review before saving' })
    await waitFor(() => expect(within(review).getByRole('heading', { name: 'Review before saving' })).toHaveFocus())
    const items = within(review).getByRole('list', { name: 'Courses in this request' })
    expect(within(items).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^Will be savedSYNC 20 SYNTHETIC Programming II/),
      expect.stringMatching(/^Will be savedSYNG 2 /),
    ])
    expect(review).toHaveTextContent('Self-reported completion: not verified against an official transcript')
    const effects = within(review).getByRole('region', { name: 'What changes on your roadmap if you confirm' })
    expect(effects).toHaveTextContent('SYNC 30: from “Locked: prerequisites not met” to “Available to take”')
    expect(pane).toHaveTextContent('The local model read this request; check that it matches what you meant.')
    // The preview went to the same course-command service as a node, as chat.
    const [previewCall] = api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/preview`)
    expect(previewCall?.body).toEqual({
      items: [
        { operation: 'mark_completed', course: { course_id: courseId('SYNC 20') } },
        { operation: 'mark_completed', course: { course_id: courseId('SYNG 2') } },
      ],
      source: 'chat',
      expected_progress_version: fixtures.chatRoadmap().progress_version,
    })
    // Nothing is saved before the student confirms.
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/confirm`)).toHaveLength(0)
    expect(statuses(circle)['SYNC 20']).toBe('available')

    await user.click(within(review).getByRole('button', { name: 'Confirm 2 changes' }))
    const saved = await within(pane).findByRole('region', { name: 'Saved' })
    expect(saved).toHaveTextContent('SYNC 20 and SYNG 2 are now recorded as completed (self-reported, not a transcript record).')
    const confirmed = api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/confirm`)[0]?.body as CourseCommandBatchConfirmRequest
    const preview = fixtures.chatBatchPreview()
    expect(confirmed).toMatchObject({
      token: preview.confirmation?.token,
      expected_progress_version: preview.progress_version,
      consent: [],
      source: 'chat',
    })
    expect(confirmed.idempotency_key).toMatch(/^chat-/)
    await waitFor(() =>
      expect(statuses(circle)).toMatchObject({ 'SYNC 20': 'counts', 'SYNG 2': 'counts', 'SYNC 30': 'available' }),
    )
    expect(screen.getByTestId('announcer')).toHaveTextContent('SYNC 20 and SYNG 2 are now recorded as completed')
    expect(await screen.findByRole('region', { name: 'Latest roadmap update' })).toHaveTextContent('SYNC 30')

    // The other view draws the same confirmed state; nothing is lost by switching.
    await user.click(within(screen.getByRole('group', { name: 'Roadmap view' })).getByRole('radio', { name: 'Rectangle' }))
    const rectangle = await region('rectangle')
    await waitFor(() =>
      expect(statuses(rectangle)).toMatchObject({ 'SYNC 20': 'counts', 'SYNG 2': 'counts', 'SYNC 30': 'available' }),
    )
    expect(writes(api)).toEqual([ADVISOR, BATCH_PREVIEW, BATCH_CONFIRM])
  })

  it('lists a locked course as not allowed and saves only what the roadmap allows', async () => {
    const user = userEvent.setup()
    const api = fakeApi(chatWorld().routes)
    renderApp(CHAT_URL)
    const area = await region('rectangle')
    const before = statuses(area)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I completed SYNC 20 and SYNC 30')
    expect(await within(pane).findByRole('note')).toHaveTextContent(
      'Read by the fixed phrase rules because the local model is not reachable',
    )
    const review = await within(pane).findByRole('region', { name: 'Review before saving' })
    const [first, second] = within(within(review).getByRole('list', { name: 'Courses in this request' })).getAllByRole(
      'listitem',
    )
    expect(first).toHaveTextContent(/^Will be savedSYNC 20/)
    expect(second).toHaveTextContent(/^Not allowedSYNC 30/)
    expect(second).toHaveTextContent('locked until its prerequisites are met')
    expect(within(review).getByRole('button', { name: 'Confirm 1 change' })).toBeInTheDocument()
    expect(previewedIds(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/preview`)[0]?.body)).toEqual([
      courseId('SYNC 20'),
      courseId('SYNC 30'),
    ])
    expect(statuses(area)).toEqual(before)
  })

  it('cancels a preview without saving, and declines it when the student asks something else', async () => {
    const user = userEvent.setup()
    const api = fakeApi(chatWorld().routes)
    renderApp(CHAT_URL)
    const area = await region('rectangle')
    const before = statuses(area)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I completed SYNC 20 and SYNG 2')
    let review = await within(pane).findByRole('region', { name: 'Review before saving' })
    await user.click(within(review).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(within(pane).queryByRole('region', { name: 'Review before saving' })).toBeNull())
    const token = fixtures.chatBatchPreview().confirmation?.token
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/cancel`).map((call) => call.body)).toEqual([
      { token, source: 'chat' },
    ])

    await ask(user, pane, 'I completed SYNC 20 and SYNG 2')
    review = await within(pane).findByRole('region', { name: 'Review before saving' })
    await ask(user, pane, 'I have Python experience')
    const proposal = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    await waitFor(() => expect(proposal).toHaveTextContent('Use your academic history'))
    expect(proposal).toHaveTextContent('Experience never completes a course')
    expect(within(proposal).getByRole('button', { name: 'Open your academic history' })).toBeInTheDocument()
    expect(within(pane).queryByRole('region', { name: 'Review before saving' })).toBeNull()
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/cancel`)).toHaveLength(2)
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/confirm`)).toHaveLength(0)
    expect(statuses(area)).toEqual(before)
  })

  it('asks which course an unclear name means and previews the one chosen', async () => {
    const user = userEvent.setup()
    const chosen = fixtures.chatBatchPreview()
    chosen.items = chosen.items.slice(0, 1)
    chosen.status_changes = chosen.status_changes.filter((change) => change.course_code !== 'SYNG 2')
    const api = fakeApi(chatWorld('start', { [BATCH_PREVIEW]: () => jsonResponse(chosen) }).routes)
    renderApp(CHAT_URL)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I finished SYNTHETIC Programming')
    const proposal = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    expect(proposal).toHaveTextContent('Needs clarification')
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/preview`)).toHaveLength(0)
    await user.click(within(proposal).getByRole('button', { name: 'Use SYNC 20' }))
    const review = await within(pane).findByRole('region', { name: 'Review before saving' })
    expect(within(review).getByRole('button', { name: 'Confirm 1 change' })).toBeInTheDocument()
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/preview`)[0]?.body).toEqual({
      items: [{ operation: 'mark_completed', course: { course_id: courseId('SYNC 20') } }],
      source: 'chat',
      expected_progress_version: fixtures.chatReplyUnclear().proposal?.progress_version,
    })
  })

  it('says nothing was saved when the preview is stale, and previews again on request', async () => {
    const user = userEvent.setup()
    const world = chatWorld('start', { [BATCH_CONFIRM]: () => errorResponse(409, 'stale_progress_version') })
    const api = fakeApi(world.routes)
    renderApp(CHAT_URL)
    const area = await region('rectangle')
    const before = statuses(area)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I completed SYNC 20 and SYNG 2')
    const review = await within(pane).findByRole('region', { name: 'Review before saving' })
    const roadmapReads = api.callsTo('GET', `${CHAT_STUDENT}/roadmap`).length
    await user.click(within(review).getByRole('button', { name: 'Confirm 2 changes' }))
    const alert = await within(pane).findByRole('alert')
    expect(alert).toHaveTextContent('Nothing was saved')
    expect(alert).toHaveTextContent('Your roadmap changed since this preview')
    expect(within(pane).queryByRole('region', { name: 'Saved' })).toBeNull()
    await waitFor(() => expect(api.callsTo('GET', `${CHAT_STUDENT}/roadmap`).length).toBeGreaterThan(roadmapReads))
    expect(statuses(area)).toEqual(before)
    expect(within(review).getByRole('button', { name: 'Confirm 2 changes' })).toHaveAttribute('aria-disabled', 'true')
    await user.click(within(alert).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/preview`)).toHaveLength(2))
  })

  it('keeps the same key when a failed confirmation is retried, so it can never be saved twice', async () => {
    const user = userEvent.setup()
    const world = chatWorld('start', { [BATCH_CONFIRM]: () => errorResponse(503, 'database_unavailable') })
    const api = fakeApi(world.routes)
    renderApp(CHAT_URL)
    const area = await region('rectangle')
    const pane = await openAdvisor(user)
    await ask(user, pane, 'I completed SYNC 20 and SYNG 2')
    const review = await within(pane).findByRole('region', { name: 'Review before saving' })
    await user.click(within(review).getByRole('button', { name: 'Confirm 2 changes' }))
    expect(await within(pane).findByRole('alert')).toHaveTextContent('Nothing was saved')
    expect(statuses(area)['SYNC 20']).toBe('available')
    api.set(BATCH_CONFIRM, () => {
      world.setStage('marked')
      return jsonResponse({ ...fixtures.chatBatchOutcome(), replayed: true, status_changes: [] })
    })
    await user.click(within(review).getByRole('button', { name: 'Confirm 2 changes' }))
    expect(await within(pane).findByRole('region', { name: 'Saved' })).toHaveTextContent('This change had already been saved.')
    const keys = api
      .callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/confirm`)
      .map((call) => (call.body as CourseCommandBatchConfirmRequest).idempotency_key)
    expect(keys).toHaveLength(2)
    expect(new Set(keys).size).toBe(1)
    await waitFor(() => expect(statuses(area)['SYNC 20']).toBe('counts'))
  })

  it('says chat requests are unavailable when only the offline model could read them', async () => {
    const user = userEvent.setup()
    const api = fakeApi(chatWorld().routes)
    renderApp(CHAT_URL)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Put down that I wrapped up SYNC 20')
    await within(pane).findByRole('article', { name: /^Answer to/ })
    expect(within(pane).getAllByRole('note')[0]).toHaveTextContent(
      'Chat requests are unavailable because the local model is not reachable',
    )
    expect(writes(api)).toEqual([ADVISOR])
  })

  it('previews and confirms a minor from chat with the minor selector’s own plan-change service', async () => {
    const user = userEvent.setup()
    const api = fakeApi(chatWorld('marked').routes)
    renderApp(CHAT_URL)
    const area = await region('rectangle')
    expect(statuses(area)['SYNR 31']).toBe('not_applicable')
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Add a math minor')
    const proposal = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    await user.click(await within(proposal).findByRole('button', { name: 'Apply change' }))
    expect(await within(proposal).findByRole('region', { name: 'Saved' })).toHaveTextContent(
      'Add the SYNTHETIC Mathematics minor to your plan.',
    )
    expect(api.callsTo('POST', `${CHAT_STUDENT}/plan/changes/preview`)[0]?.body).toEqual({
      change: fixtures.chatReplyMinor().proposal?.action?.change,
    })
    const confirmed = api.callsTo('POST', `${CHAT_STUDENT}/plan/changes/confirm`)[0]?.body as PlanChangeConfirmRequest
    expect(confirmed).toMatchObject({
      change: fixtures.chatPlanPreview().change,
      expected_progress_version: fixtures.chatPlanPreview().progress_version,
      source: 'chat',
    })
    await waitFor(() => expect(statuses(area)['SYNR 31']).toBe('counts'))
    expect(writes(api)).toEqual([ADVISOR, PLAN_PREVIEW, PLAN_CONFIRM])
    expect(api.callsTo('POST', `${CHAT_STUDENT}/course-commands/batch/cancel`)).toHaveLength(0)
    expect(writes(api)).not.toContain(BATCH_CANCEL)
  })
})
