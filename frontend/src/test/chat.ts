/**
 * A stateful fake backend for the SYNTHETIC chat student (a second
 * minor-selector student; see fixtures/README.md). Every payload is a real API
 * response captured from the backend; this fake only serves the one that
 * matches what the student has confirmed so far, as the backend would, and
 * records every request so tests can check what was (and was not) sent.
 */
import type { AdvisorReplyResponse, CourseCommandBatchPreviewRequest, RoadmapResponse } from '../api/generated/contract.ts'
import type { Draft } from './fixtures.ts'
import { CHAT_STUDENT_ID, fixtures } from './fixtures.ts'
import { type Routes } from './api.ts'
import { HEALTHY, jsonResponse } from './http.ts'

export const CHAT_STUDENT = `/api/v1/students/${CHAT_STUDENT_ID}`
export const CHAT_URL = `/?student=${CHAT_STUDENT_ID}`
export const ADVISOR = `POST ${CHAT_STUDENT}/advisor/messages`
export const BATCH_PREVIEW = `POST ${CHAT_STUDENT}/course-commands/batch/preview`
export const BATCH_CONFIRM = `POST ${CHAT_STUDENT}/course-commands/batch/confirm`
export const BATCH_CANCEL = `POST ${CHAT_STUDENT}/course-commands/batch/cancel`
export const PLAN_PREVIEW = `POST ${CHAT_STUDENT}/plan/changes/preview`
export const PLAN_CONFIRM = `POST ${CHAT_STUDENT}/plan/changes/confirm`

/** What the student has confirmed: nothing, the two courses, then the mathematics minor. */
export type ChatStage = 'start' | 'marked' | 'minor'

const ROADMAPS: Readonly<Record<ChatStage, () => Draft<RoadmapResponse>>> = {
  start: fixtures.chatRoadmap,
  marked: fixtures.chatRoadmapAfter,
  minor: fixtures.chatRoadmapMinor,
}

/** The advisor's reply to each scripted message. */
export const CHAT_REPLIES: Readonly<Record<string, () => Draft<AdvisorReplyResponse>>> = {
  'I completed SYNC 20 and SYNG 2': fixtures.chatReplyCourses,
  'I completed SYNC 20 and SYNC 30': fixtures.chatReplyPartial,
  'I finished SYNTHETIC Programming': fixtures.chatReplyUnclear,
  'Put down that I wrapped up SYNC 20': fixtures.chatReplyUnavailable,
  'Add a math minor': fixtures.chatReplyMinor,
  'I have Python experience': fixtures.advisorProposalExperience,
}

export interface ChatWorld {
  readonly routes: Routes
  stage(): ChatStage
  /** Moves the backend to another state (for example after a change made elsewhere). */
  setStage(stage: ChatStage): void
}

/** The course ids a batch preview request names (by id), in order. */
export function previewedIds(body: unknown): number[] {
  return (body as CourseCommandBatchPreviewRequest).items.map((item) => item.course.course_id ?? -1)
}

export function chatWorld(initial: ChatStage = 'start', extra: Routes = {}): ChatWorld {
  let stage = initial
  const full = fixtures.chatBatchPreview()
  const fullIds = full.items.map((item) => item.decision?.course_id ?? -2)
  const routes: Routes = {
    [`GET ${CHAT_STUDENT}`]: fixtures.chatSnapshot(),
    [`GET ${CHAT_STUDENT}/roadmap`]: () => jsonResponse(ROADMAPS[stage]()),
    [`GET ${CHAT_STUDENT}/plan/minor-options`]: () =>
      jsonResponse(stage === 'minor' ? fixtures.selectorOptionsMath() : fixtures.selectorOptions()),
    'GET /api/v1/citations': fixtures.selectorCitations(),
    'GET /api/v1/universities': fixtures.selectorUniversities(),
    'GET /api/v1/catalogs/*/programs': fixtures.selectorMajors(),
    'GET /api/v1/health': HEALTHY,
    // The local AI advisor's status: Ollama not installed (these fixtures were captured offline).
    'GET /api/v1/health/assistant': fixtures.assistantStatusUnavailable(),
    [ADVISOR]: ({ body }) => {
      const message = (body as { message: string }).message
      const reply = CHAT_REPLIES[message]
      if (reply === undefined) throw new Error(`No advisor reply is scripted for ${message}`)
      return jsonResponse(reply())
    },
    [BATCH_PREVIEW]: ({ body }) => {
      const ids = previewedIds(body)
      if (ids.length === fullIds.length && ids.every((id, index) => id === fullIds[index])) {
        return jsonResponse(fixtures.chatBatchPreview())
      }
      return jsonResponse(fixtures.chatBatchPreviewPartial())
    },
    [BATCH_CONFIRM]: () => {
      stage = 'marked'
      return jsonResponse(fixtures.chatBatchOutcome())
    },
    [BATCH_CANCEL]: () => jsonResponse(fixtures.chatBatchCancel()),
    [PLAN_PREVIEW]: () => jsonResponse(fixtures.chatPlanPreview()),
    [PLAN_CONFIRM]: () => {
      stage = 'minor'
      return jsonResponse(fixtures.chatPlanOutcome())
    },
    ...extra,
  }
  return {
    routes,
    stage: () => stage,
    setStage: (next) => {
      stage = next
    },
  }
}
