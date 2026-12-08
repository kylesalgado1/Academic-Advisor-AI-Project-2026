import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AdvisorReplyResponse } from '../../api/generated/contract.ts'
import { deferred, errorResponse, fakeApi } from '../../test/api.ts'
import { fixtures } from '../../test/fixtures.ts'
import { jsonResponse } from '../../test/http.ts'
import { SELECTOR_STUDENT, SELECTOR_URL, selectorWorld } from '../../test/minorSelector.ts'
import { renderApp } from '../../test/render.tsx'

const ADVISOR = `POST ${SELECTOR_STUDENT}/advisor/messages`

/** Answers every advisor message from a script keyed by the message text. */
function advisorRoutes(replies: Record<string, () => AdvisorReplyResponse>) {
  return {
    [ADVISOR]: ({ body }: { body: unknown }) => {
      const message = (body as { message: string }).message
      const reply = replies[message]
      if (reply === undefined) throw new Error(`No advisor reply is scripted for ${message}`)
      return jsonResponse(reply())
    },
  }
}

const REPLIES = {
  'Why is SYNC 30 locked?': fixtures.advisorLocked,
  'I completed SYNC 20': fixtures.advisorProposalCompleted,
  'I completed SYNC 30': fixtures.advisorProposalLocked,
  'Add a math minor': fixtures.advisorProposalMinor,
  'What changes if I switch my major?': fixtures.advisorSwitch,
}

async function region(mode: 'rectangle' | 'circle'): Promise<HTMLElement> {
  return screen.findByRole('region', { name: new RegExp(`Roadmap \\(${mode} view\\)`) })
}

function statuses(area: HTMLElement): Record<string, string | undefined> {
  return Object.fromEntries(
    within(area)
      .getAllByRole('button')
      .filter((button) => button.hasAttribute('data-course-card'))
      .map((button) => [button.dataset.courseCard ?? '', button.dataset.status]),
  )
}

async function openAdvisor(user: ReturnType<typeof userEvent.setup>): Promise<HTMLElement> {
  const toggle = await screen.findByRole('button', { name: /^Advisor/ })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await user.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  return screen.getByRole('region', { name: /^Advisor/ })
}

async function ask(user: ReturnType<typeof userEvent.setup>, pane: HTMLElement, message: string): Promise<void> {
  const box = within(pane).getByRole('textbox', { name: 'Ask a question or describe a change' })
  await user.clear(box)
  await user.type(box, message)
  await user.click(within(pane).getByRole('button', { name: 'Ask' }))
}

describe('Advisor pane (optional; SYNTHETIC minor-selector student)', () => {
  it('is collapsed and silent until asked: the roadmap needs no advisor or model', async () => {
    const api = fakeApi(selectorWorld('none', advisorRoutes(REPLIES)).routes)
    renderApp(SELECTOR_URL)
    await region('rectangle')
    expect(await screen.findByRole('button', { name: /^Advisor/ })).toHaveAttribute('aria-expanded', 'false')
    expect(api.callsTo('POST', `${SELECTOR_STUDENT}/advisor/messages`)).toHaveLength(0)
  })

  it('separates verified facts from what is not verified when the local model is offline', async () => {
    const user = userEvent.setup()
    const api = fakeApi(selectorWorld('none', advisorRoutes(REPLIES)).routes)
    renderApp(SELECTOR_URL)
    const area = await region('rectangle')
    const before = statuses(area)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Why is SYNC 30 locked?')

    const answer = await within(pane).findByRole('article', { name: 'Answer to “Why is SYNC 30 locked?”' })
    await waitFor(() => expect(within(answer).getByRole('heading', { level: 3 })).toHaveFocus())
    expect(within(answer).getByRole('note')).toHaveTextContent('The local model is not reachable')
    const facts = within(answer).getByRole('region', { name: 'Verified facts' })
    expect(facts).toHaveTextContent('F3')
    expect(facts).toHaveTextContent('Not met for SYNC 30: SYNC 20')
    const sources = within(facts).getAllByRole('link', { name: /Official source/ })
    expect(sources.length).toBeGreaterThan(0)
    for (const link of sources) {
      expect(link).toHaveAttribute('href', expect.stringMatching(/^https:\/\//))
      expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    }
    expect(within(answer).queryByRole('region', { name: /Explanation by the local model/ })).toBeNull()
    expect(answer).toHaveTextContent(/No catalog quotes: /)
    expect(api.callsTo('POST', `${SELECTOR_STUDENT}/advisor/messages`)[0]?.body).toEqual({ message: 'Why is SYNC 30 locked?' })
    // Asking changed nothing on the roadmap.
    expect(statuses(area)).toEqual(before)
  })

  it('shows checked model wording with links to the facts it cites', async () => {
    const user = userEvent.setup()
    fakeApi(selectorWorld('none', advisorRoutes({ 'Why is SYNC 30 locked?': fixtures.advisorLockedChecked })).routes)
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Why is SYNC 30 locked?')
    const wording = await within(pane).findByRole('region', { name: 'Explanation by the local model (qwen3:8b)' })
    expect(wording).toHaveTextContent('SYNC 30 is locked because SYNC 20 is not completed.')
    const link = within(wording).getByRole('link', { name: 'F3' })
    const target = document.getElementById((link.getAttribute('href') ?? '').slice(1))
    expect(target).toHaveTextContent('Not met for SYNC 30')
    expect(wording).toHaveTextContent('the verified facts decide')
  })

  it('turns requests into proposals and previews them, never saving anything on its own', async () => {
    const user = userEvent.setup()
    // The SYNTHETIC chat student's preview of the same catalog's SYNC 20, alone.
    const preview = fixtures.chatBatchPreview()
    preview.items = preview.items.slice(0, 1)
    const api = fakeApi(
      selectorWorld('none', {
        ...advisorRoutes(REPLIES),
        [`POST ${SELECTOR_STUDENT}/course-commands/batch/preview`]: () => jsonResponse(preview),
        [`POST ${SELECTOR_STUDENT}/course-commands/batch/cancel`]: () => jsonResponse(fixtures.chatBatchCancel()),
      }).routes,
    )
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)

    await ask(user, pane, 'I completed SYNC 20')
    let proposal = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    expect(proposal).toHaveTextContent('Ready to confirm')
    expect(proposal).toHaveTextContent('Record SYNC 20 as completed (self-reported).')
    expect(within(proposal).getByRole('region', { name: 'If you confirm it' })).toHaveTextContent('Nothing changes until you confirm.')
    const review = await within(proposal).findByRole('region', { name: 'Review before saving' })
    expect(review).toHaveTextContent('Nothing is saved until you confirm.')
    const sync20 = fixtures.selectorRoadmap().roadmap.nodes.find((node) => node.course_code === 'SYNC 20')
    await user.click(within(proposal).getAllByRole('button', { name: 'Show SYNC 20 on the roadmap' })[0] as HTMLElement)
    await waitFor(() => expect(new URLSearchParams(window.location.search).get('course')).toBe(String(sync20?.course_id)))

    await ask(user, pane, 'I completed SYNC 30')
    proposal = await within(pane).findByRole('article', { name: 'Proposed change (not applied)' })
    await waitFor(() => expect(proposal).toHaveTextContent('Not allowed'))
    expect(proposal).toHaveTextContent('locked')
    expect(within(pane).queryByRole('region', { name: 'Review before saving' })).toBeNull()

    await ask(user, pane, 'Add a math minor')
    await waitFor(() => expect(within(pane).getByRole('article')).toHaveTextContent('Add the SYNTHETIC Mathematics minor to your plan.'))
    expect(await within(pane).findByRole('button', { name: 'Apply change' })).toBeInTheDocument()
    // Previews only (the unconfirmed course preview declined): no confirmation was sent.
    const writes = api.calls.filter((call) => call.method !== 'GET').map((call) => call.path)
    expect(writes).toEqual([
      `${SELECTOR_STUDENT}/advisor/messages`,
      `${SELECTOR_STUDENT}/course-commands/batch/preview`,
      `${SELECTOR_STUDENT}/course-commands/batch/cancel`,
      `${SELECTOR_STUDENT}/advisor/messages`,
      `${SELECTOR_STUDENT}/advisor/messages`,
      `${SELECTOR_STUDENT}/plan/changes/preview`,
    ])
  })

  it('offers questions about the selected course and keeps its answer in both views', async () => {
    const user = userEvent.setup()
    const roadmap = fixtures.selectorRoadmap()
    const locked = roadmap.roadmap.nodes.find((node) => node.course_code === 'SYNC 30')
    if (locked === undefined) throw new Error('SYNC 30 is missing from the fixture')
    const api = fakeApi(selectorWorld('none', advisorRoutes(REPLIES)).routes)
    renderApp(`${SELECTOR_URL}&view=circle&course=${locked.course_id}`)
    const circle = await region('circle')
    const before = statuses(circle)
    const pane = await openAdvisor(user)
    const suggestions = within(pane).getByRole('group', { name: 'Suggested questions' })
    await user.click(within(suggestions).getByRole('button', { name: 'Why is SYNC 30 locked?' }))
    expect(await within(pane).findByRole('region', { name: 'Verified facts' })).toHaveTextContent('Not met for SYNC 30')
    expect(api.callsTo('POST', `${SELECTOR_STUDENT}/advisor/messages`)[0]?.body).toEqual({
      message: 'Why is SYNC 30 locked?',
      course_id: locked.course_id,
    })

    await user.click(within(screen.getByRole('group', { name: 'Roadmap view' })).getByRole('radio', { name: 'Rectangle' }))
    const rectangle = await region('rectangle')
    expect(statuses(rectangle)).toEqual(before)
    // The same pane and answer, beside the other view.
    expect(within(pane).getByRole('region', { name: 'Verified facts' })).toHaveTextContent('Not met for SYNC 30')
    await user.click(within(suggestions).getByRole('button', { name: 'What changes if I switch my major?' }))
    await waitFor(() => expect(within(pane).getByRole('article', { name: /^Answer to/ })).toHaveTextContent('keeps every record unchanged'))
    expect(statuses(rectangle)).toEqual(before)
  })

  it('reports a failed request with a retry, and shows progress while waiting', async () => {
    const user = userEvent.setup()
    const slow = deferred()
    const api = fakeApi(selectorWorld('none', { [ADVISOR]: slow.handler }).routes)
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    await ask(user, pane, 'Why is SYNC 30 locked?')
    expect(await within(pane).findByRole('status')).toHaveTextContent('Checking your roadmap')
    slow.resolve(errorResponse(500, 'internal_error'))
    expect(await within(pane).findByRole('alert')).toHaveTextContent('The advisor could not answer')
    api.set(ADVISOR, () => jsonResponse(fixtures.advisorLocked()))
    await user.click(within(pane).getByRole('button', { name: /Try again|Retry/ }))
    expect(await within(pane).findByRole('region', { name: 'Verified facts' })).toBeInTheDocument()
  })
})

const STATUS = '/api/v1/health/assistant'

describe('Local AI status in the advisor pane (truthful when Ollama is missing)', () => {
  it('is asked only once the pane opens, and says the AI advisor is unavailable and what still works', async () => {
    const user = userEvent.setup()
    const api = fakeApi(selectorWorld('none', advisorRoutes(REPLIES)).routes)
    renderApp(SELECTOR_URL)
    const area = await region('rectangle')
    const before = statuses(area)
    expect(api.callsTo('GET', STATUS)).toHaveLength(0)

    const pane = await openAdvisor(user)
    const note = await within(pane).findByRole('region', { name: 'AI advisor unavailable' })
    expect(note).toHaveTextContent('Ollama does not appear to be installed')
    expect(note).toHaveTextContent('ollama pull qwen3:8b')
    expect(note).toHaveTextContent('The roadmap, setup, and every course and plan change work as usual.')
    expect(screen.getByRole('button', { name: /^Advisor \(optional\) · AI unavailable$/ })).toHaveAttribute('aria-expanded', 'true')
    expect(api.callsTo('GET', STATUS)).toHaveLength(1)
    expect(api.callsTo('GET', STATUS)[0]?.search).toBe('')

    // The verified answer still arrives, and the roadmap is unchanged.
    await ask(user, pane, 'Why is SYNC 30 locked?')
    expect(await within(pane).findByRole('region', { name: 'Verified facts' })).toHaveTextContent('Not met for SYNC 30')
    expect(statuses(area)).toEqual(before)
    expect(api.callsTo('GET', STATUS)).toHaveLength(1)
  })

  it('checks again on request and says when the local model is ready', async () => {
    const user = userEvent.setup()
    const api = fakeApi(
      selectorWorld('none', {
        [`GET ${STATUS}`]: ({ url }) =>
          jsonResponse(url.searchParams.get('refresh') === 'true' ? fixtures.assistantStatusAvailable() : fixtures.assistantStatusUnavailable()),
      }).routes,
    )
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    const note = await within(pane).findByRole('region', { name: 'AI advisor unavailable' })
    await user.click(within(note).getByRole('button', { name: 'Check again' }))
    expect(await within(pane).findByText('Local AI model ready (qwen3:8b).')).toBeInTheDocument()
    expect(within(pane).queryByRole('region', { name: 'AI advisor unavailable' })).not.toBeInTheDocument()
    expect(api.callsTo('GET', STATUS).map((call) => call.search)).toEqual(['', '?refresh=true'])
    expect(screen.getByRole('button', { name: /^Advisor \(optional\) · local AI ready$/ })).toBeInTheDocument()
    expect(screen.getByTestId('announcer')).toHaveTextContent('Local AI model ready (qwen3:8b).')
  })

  it('names a missing chat model with the command that installs it', async () => {
    const user = userEvent.setup()
    fakeApi(selectorWorld('none', { [`GET ${STATUS}`]: fixtures.assistantStatusModelMissing() }).routes)
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    const note = await within(pane).findByRole('region', { name: 'AI advisor unavailable' })
    expect(note).toHaveTextContent('the chat model qwen3:8b is not installed')
    expect(note).toHaveTextContent("Install it with 'ollama pull qwen3:8b'")
  })

  it('checks again when an answer shows that the local model stopped answering', async () => {
    const user = userEvent.setup()
    const api = fakeApi(
      selectorWorld('none', {
        ...advisorRoutes(REPLIES),
        [`GET ${STATUS}`]: ({ url }) =>
          jsonResponse(url.searchParams.get('refresh') === 'true' ? fixtures.assistantStatusUnavailable() : fixtures.assistantStatusAvailable()),
      }).routes,
    )
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    expect(await within(pane).findByText('Local AI model ready (qwen3:8b).')).toBeInTheDocument()
    // This answer was produced with the model offline ("not reachable").
    await ask(user, pane, 'Why is SYNC 30 locked?')
    expect(await within(pane).findByRole('region', { name: 'AI advisor unavailable' })).toBeInTheDocument()
    expect(api.callsTo('GET', STATUS).map((call) => call.search)).toEqual(['', '?refresh=true'])
    // One check per answer: asking again while it stays unavailable asks nothing more.
    await ask(user, pane, 'What changes if I switch my major?')
    await waitFor(() => expect(within(pane).getByRole('article', { name: /^Answer to/ })).toHaveTextContent('keeps every record unchanged'))
    expect(api.callsTo('GET', STATUS)).toHaveLength(2)
  })

  it('a failed status check never blocks the advisor', async () => {
    const user = userEvent.setup()
    fakeApi(selectorWorld('none', { ...advisorRoutes(REPLIES), [`GET ${STATUS}`]: () => errorResponse(500, 'internal_error') }).routes)
    renderApp(SELECTOR_URL)
    const pane = await openAdvisor(user)
    expect(await within(pane).findByText('The local AI model could not be checked:')).toBeInTheDocument()
    await ask(user, pane, 'Why is SYNC 30 locked?')
    expect(await within(pane).findByRole('region', { name: 'Verified facts' })).toHaveTextContent('Not met for SYNC 30')
  })
})
