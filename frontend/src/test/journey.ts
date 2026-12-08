/**
 * A stateful fake backend for the SYNTHETIC journey student (a third
 * minor-selector student; see fixtures/README.md), with the local model offline
 * throughout. Every payload is a real API response captured from the backend;
 * this fake only serves the one that matches what the student has confirmed so
 * far, as the backend would, and records every request.
 */
import type { AdvisorReplyResponse, MinorOptionListResponse, PlanChangePreviewRequest, RoadmapResponse } from '../api/generated/contract.ts'
import { type Routes } from './api.ts'
import type { Draft } from './fixtures.ts'
import { fixtures, JOURNEY_STUDENT_ID } from './fixtures.ts'
import { HEALTHY, jsonResponse } from './http.ts'

export const JOURNEY_STUDENT = `/api/v1/students/${JOURNEY_STUDENT_ID}`
export const JOURNEY_URL = `/?student=${JOURNEY_STUDENT_ID}`
export const JOURNEY_ADVISOR = `POST ${JOURNEY_STUDENT}/advisor/messages`
export const JOURNEY_PLAN_PREVIEW = `POST ${JOURNEY_STUDENT}/plan/changes/preview`
export const JOURNEY_PLAN_CONFIRM = `POST ${JOURNEY_STUDENT}/plan/changes/confirm`
export const JOURNEY_BATCH_PREVIEW = `POST ${JOURNEY_STUDENT}/course-commands/batch/preview`
export const JOURNEY_BATCH_CONFIRM = `POST ${JOURNEY_STUDENT}/course-commands/batch/confirm`

/** No minor, the mathematics minor, SYNR 41 confirmed from chat, then the minor removed. */
export type JourneyStage = 'none' | 'math' | 'chat' | 'removed'

const ROADMAPS: Readonly<Record<JourneyStage, () => Draft<RoadmapResponse>>> = {
  none: fixtures.journeyRoadmap,
  math: fixtures.journeyRoadmapMath,
  chat: fixtures.journeyRoadmapChat,
  removed: fixtures.journeyRoadmapRemoved,
}

const OPTIONS: Readonly<Record<JourneyStage, () => Draft<MinorOptionListResponse>>> = {
  none: fixtures.journeyOptions,
  math: fixtures.journeyOptionsMath,
  chat: fixtures.journeyOptionsMath,
  removed: fixtures.journeyOptionsRemoved,
}

/** The advisor's reply to each scripted message (the local model offline). */
export const JOURNEY_REPLIES: Readonly<Record<string, () => Draft<AdvisorReplyResponse>>> = {
  'I completed SYNR 41': fixtures.journeyReplyCourse,
  'I completed SYNC 30': fixtures.journeyReplyLocked,
  'Why is SYNC 30 locked?': fixtures.journeyReplyQuestion,
}

export interface JourneyWorld {
  readonly routes: Routes
  stage(): JourneyStage
}

export function journeyWorld(initial: JourneyStage = 'none', extra: Routes = {}): JourneyWorld {
  let stage = initial
  const routes: Routes = {
    [`GET ${JOURNEY_STUDENT}`]: fixtures.journeySnapshot(),
    [`GET ${JOURNEY_STUDENT}/roadmap`]: () => jsonResponse(ROADMAPS[stage]()),
    [`GET ${JOURNEY_STUDENT}/plan/minor-options`]: () => jsonResponse(OPTIONS[stage]()),
    'GET /api/v1/citations': fixtures.selectorCitations(),
    'GET /api/v1/universities': fixtures.selectorUniversities(),
    'GET /api/v1/catalogs/*/programs': fixtures.selectorMajors(),
    'GET /api/v1/health': HEALTHY,
    'GET /api/v1/health/assistant': fixtures.assistantStatusUnavailable(),
    [JOURNEY_PLAN_PREVIEW]: ({ body }) => {
      const { change } = body as PlanChangePreviewRequest
      if (change.kind === 'add_minor' && stage === 'none') return jsonResponse(fixtures.journeyPreviewAdd())
      if (change.kind === 'remove_minor' && stage === 'chat') return jsonResponse(fixtures.journeyPreviewRemove())
      throw new Error(`No plan preview is scripted for ${change.kind} at stage ${stage}`)
    },
    [JOURNEY_PLAN_CONFIRM]: ({ body }) => {
      const { change } = body as PlanChangePreviewRequest
      if (change.kind === 'add_minor') {
        stage = 'math'
        return jsonResponse(fixtures.journeyOutcomeAdd())
      }
      stage = 'removed'
      return jsonResponse(fixtures.journeyOutcomeRemove())
    },
    [JOURNEY_ADVISOR]: ({ body }) => {
      const message = (body as { message: string }).message
      const reply = JOURNEY_REPLIES[message]
      if (reply === undefined) throw new Error(`No advisor reply is scripted for ${message}`)
      return jsonResponse(reply())
    },
    [JOURNEY_BATCH_PREVIEW]: () => jsonResponse(fixtures.journeyBatchPreview()),
    [JOURNEY_BATCH_CONFIRM]: () => {
      stage = 'chat'
      return jsonResponse(fixtures.journeyBatchOutcome())
    },
    ...extra,
  }
  return { routes, stage: () => stage }
}
