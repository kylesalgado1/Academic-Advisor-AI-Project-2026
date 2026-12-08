/**
 * Acceptance: the student journey through the whole app, with the local AI
 * model offline throughout (SYNTHETIC journey student; every payload is a real
 * backend response, see src/test/fixtures/README.md).
 *
 * Computing major, no minor -> add the mathematics minor (previewed, then
 * applied) -> one merged graph with the shared course once -> rectangle and
 * circle views show the same saved statuses -> "I completed SYNR 41" from chat
 * (read by the fixed rules, previewed, explicitly confirmed) -> a locked course
 * refused -> the minor removed (the chat completion stays, now not applied) ->
 * reload -> the same state. The backend's acceptance tests check the same journey
 * against the database (backend/tests/test_acceptance.py).
 */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { RoadmapResponse } from '../api/generated/contract.ts'
import { fakeApi } from '../test/api.ts'
import { type Draft, fixtures } from '../test/fixtures.ts'
import {
  JOURNEY_ADVISOR,
  JOURNEY_BATCH_CONFIRM,
  JOURNEY_BATCH_PREVIEW,
  JOURNEY_PLAN_CONFIRM,
  JOURNEY_PLAN_PREVIEW,
  JOURNEY_URL,
  journeyWorld,
} from '../test/journey.ts'
import { renderApp } from '../test/render.tsx'

type User = ReturnType<typeof userEvent.setup>
type Mode = 'rectangle' | 'circle'

const MATH = 'SYNTHETIC Mathematics minor'
const ROADMAPS = [
  fixtures.journeyRoadmap(),
  fixtures.journeyRoadmapMath(),
  fixtures.journeyRoadmapChat(),
  fixtures.journeyRoadmapRemoved(),
]
/** Course codes by id, over every roadmap of the journey. */
const CODES = new Map(ROADMAPS.flatMap((roadmap) => roadmap.roadmap.nodes.map((node) => [String(node.course_id), node.course_code] as const)))

/** What the backend says each course's status is. */
function expected(roadmap: Draft<RoadmapResponse>): Record<string, string> {
  return Object.fromEntries(roadmap.roadmap.nodes.map((node) => [node.course_code, node.status]))
}

async function region(mode: Mode): Promise<HTMLElement> {
  return screen.findByRole('region', { name: new RegExp(`Roadmap \\(${mode} view\\)`) })
}

function cards(area: HTMLElement): HTMLElement[] {
  return within(area)
    .getAllByRole('button')
    .filter((button) => button.hasAttribute('data-course-card'))
}

/** Each drawn course's status, by course code. */
function statuses(area: HTMLElement): Record<string, string | undefined> {
  return Object.fromEntries(cards(area).map((button) => [CODES.get(button.dataset.courseCard ?? '') ?? '', button.dataset.status]))
}

async function show(user: User, mode: Mode): Promise<HTMLElement> {
  const label = mode === 'rectangle' ? 'Rectangle' : 'Circle'
  await user.click(within(screen.getByRole('group', { name: 'Roadmap view' })).getByRole('radio', { name: label }))
  return region(mode)
}

/** Both views draw exactly the backend's saved statuses (the view switch reloads nothing). */
async function expectBothViews(user: User, roadmap: Draft<RoadmapResponse>): Promise<void> {
  const want = expected(roadmap)
  const rectangle = await show(user, 'rectangle')
  await waitFor(() => expect(statuses(rectangle)).toEqual(want))
  const circle = await show(user, 'circle')
  await waitFor(() => expect(statuses(circle)).toEqual(want))
  expect(cards(circle).every((button) => button.dataset.courseShape === 'circle')).toBe(true)
  await show(user, 'rectangle')
}

async function planBar(): Promise<HTMLElement> {
  return screen.findByRole('region', { name: 'Your plan' })
}

function minorShown(plan: HTMLElement): string {
  return within(plan).getByTestId('plan-minor').textContent ?? ''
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

function card(area: HTMLElement, code: string): HTMLElement {
  const found = cards(area).filter((button) => CODES.get(button.dataset.courseCard ?? '') === code)
  expect(found).toHaveLength(1)
  return found[0] as HTMLElement
}

describe('Acceptance: computing major + optional math minor, chat change, removal, reload (Ollama offline)', () => {
  it('keeps both views in sync with the saved statuses and preserves the history through every change', async () => {
    const user = userEvent.setup()
    const world = journeyWorld()
    const api = fakeApi(world.routes)
    const writes = (): string[] => api.calls.filter((call) => call.method !== 'GET').map((call) => `${call.method} ${call.path}`)
    const first = renderApp(JOURNEY_URL)

    // 1. The computing major without a minor, the same in both views.
    let plan = await planBar()
    expect(minorShown(plan)).toBe('None')
    await expectBothViews(user, fixtures.journeyRoadmap())
    expect(document.querySelector('[data-track="minor"]')).toBeNull()

    // 2. Add the mathematics minor: previewed first, applied only on "Apply change".
    await user.click(within(plan).getByRole('button', { name: 'Add minor' }))
    const list = await within(plan).findByRole('group', { name: 'Minor' })
    await user.click(within(list).getByRole('radio', { name: `${MATH} Verified rules` }))
    await user.click(within(plan).getByRole('button', { name: 'Preview minor change' }))
    const review = await within(plan).findByRole('region', { name: `Review: Set your minor to ${MATH}` })
    expect(review).toHaveTextContent('SYNR 30 counts toward Major and Minor: a verified university policy allows both uses; its units count once.')
    expect(writes()).toEqual([JOURNEY_PLAN_PREVIEW])
    await user.click(within(review).getByRole('button', { name: 'Apply change' }))
    await waitFor(() => expect(minorShown(plan)).toBe(MATH))
    expect(world.stage()).toBe('math')

    // The merged graph: the shared course once, marked shared, in both views.
    const merged = fixtures.journeyRoadmapMath()
    await expectBothViews(user, merged)
    let rectangle = await region('rectangle')
    expect(card(rectangle, 'SYNR 30')).toHaveAccessibleName(/Shared: major and minor requirement$/)
    expect(card(rectangle, 'SYNR 30')).toHaveTextContent('Shared')
    expect(document.querySelector('[data-track="minor"]')).not.toBeNull()
    // The highlight filter changes what stands out, never a status.
    await user.click(within(screen.getByRole('group', { name: 'Highlight' })).getByRole('radio', { name: /^Shared/ }))
    await waitFor(() => expect(card(rectangle, 'SYNR 30')).toHaveAttribute('data-emphasis', 'member'))
    expect(statuses(rectangle)).toEqual(expected(merged))
    await user.click(within(screen.getByRole('group', { name: 'Highlight' })).getByRole('radio', { name: /^Both/ }))

    // 3. Chat with the model offline: the truthful status, then a request read by the rules.
    const pane = await openAdvisor(user)
    expect(await within(pane).findByRole('region', { name: 'AI advisor unavailable' })).toHaveTextContent(
      'The roadmap, setup, and every course and plan change work as usual.',
    )
    await ask(user, pane, 'I completed SYNR 41')
    expect(await within(pane).findByRole('note')).toHaveTextContent('Read by the fixed phrase rules because the local model is not reachable')
    const chatReview = await within(pane).findByRole('region', { name: 'Review before saving' })
    expect(chatReview).toHaveTextContent('Will be saved')
    expect(chatReview).toHaveTextContent('SYNR 41')
    expect(writes()).toEqual([JOURNEY_PLAN_PREVIEW, JOURNEY_PLAN_CONFIRM, JOURNEY_ADVISOR, JOURNEY_BATCH_PREVIEW])
    expect(statuses(rectangle)['SYNR 41']).toBe('available')
    await user.click(within(chatReview).getByRole('button', { name: 'Confirm 1 change' }))
    expect(await within(pane).findByRole('region', { name: 'Saved' })).toHaveTextContent(
      'SYNR 41 is now recorded as completed (self-reported, not a transcript record).',
    )
    const confirmed = api.callsTo('POST', JOURNEY_BATCH_CONFIRM.slice('POST '.length))
    expect(confirmed).toHaveLength(1)
    expect(confirmed[0]?.body).toMatchObject({
      token: fixtures.journeyBatchPreview().confirmation?.token,
      expected_progress_version: fixtures.journeyBatchPreview().progress_version,
      source: 'chat',
    })
    await waitFor(() => expect(statuses(rectangle)).toEqual(expected(fixtures.journeyRoadmapChat())))
    await expectBothViews(user, fixtures.journeyRoadmapChat())

    // 4. A locked course is refused from chat; nothing is previewed or saved.
    await ask(user, pane, 'I completed SYNC 30')
    const refused = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    expect(refused).toHaveTextContent('Not allowed')
    expect(refused).toHaveTextContent('it is locked until its prerequisites are met')
    expect(writes()).toEqual([
      JOURNEY_PLAN_PREVIEW,
      JOURNEY_PLAN_CONFIRM,
      JOURNEY_ADVISOR,
      JOURNEY_BATCH_PREVIEW,
      JOURNEY_BATCH_CONFIRM,
      JOURNEY_ADVISOR,
    ])
    rectangle = await region('rectangle')
    expect(statuses(rectangle)['SYNC 30']).toBe('locked')

    // 5. Remove the minor: previewed, applied; SYNR 41 stays completed, now not applied.
    plan = await planBar()
    await user.click(within(plan).getByRole('button', { name: 'Remove minor' }))
    const removal = await within(plan).findByRole('region', { name: 'Review: Remove your minor' })
    await user.click(within(removal).getByRole('button', { name: 'Apply change' }))
    await waitFor(() => expect(minorShown(plan)).toBe('None'))
    expect(world.stage()).toBe('removed')
    const removed = fixtures.journeyRoadmapRemoved()
    await expectBothViews(user, removed)
    rectangle = await region('rectangle')
    for (const code of ['SYNR 41', 'SYNR 31']) {
      expect(card(rectangle, code)).toHaveAccessibleName(/Completed: not applied to your plan, self-reported/)
    }
    expect(document.querySelector('[data-track="minor"]')).toBeNull()

    // 6. Reload: a new page with an empty cache reads the same saved state back.
    first.unmount()
    renderApp(`${JOURNEY_URL}&view=circle`)
    const circle = await region('circle')
    await waitFor(() => expect(statuses(circle)).toEqual(expected(removed)))
    expect(minorShown(await planBar())).toBe('None')
    expect(writes()).toEqual([
      JOURNEY_PLAN_PREVIEW,
      JOURNEY_PLAN_CONFIRM,
      JOURNEY_ADVISOR,
      JOURNEY_BATCH_PREVIEW,
      JOURNEY_BATCH_CONFIRM,
      JOURNEY_ADVISOR,
      JOURNEY_PLAN_PREVIEW,
      JOURNEY_PLAN_CONFIRM,
    ])
  })

  it('answers from verified facts while the local model is offline', async () => {
    const user = userEvent.setup()
    fakeApi(journeyWorld('math').routes)
    renderApp(JOURNEY_URL)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Why is SYNC 30 locked?')
    const answer = await within(pane).findByRole('article', { name: 'Answer to “Why is SYNC 30 locked?”' })
    expect(answer).toHaveTextContent('The local model is not reachable (Ollama is not installed or not running)')
    expect(within(answer).getByRole('region', { name: 'Verified facts' })).toHaveTextContent('Not met for SYNC 30')
    expect(within(answer).queryByRole('heading', { name: /Explanation by the local model/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Advisor \(optional\) · AI unavailable$/ })).toBeInTheDocument()
  })
})
