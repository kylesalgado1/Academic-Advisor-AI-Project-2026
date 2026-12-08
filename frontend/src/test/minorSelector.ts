/**
 * A stateful fake backend for the SYNTHETIC minor-selector student (catalog
 * year 2094; see fixtures/README.md). Every payload is a real API response
 * captured from the backend; this fake only serves the one that matches the
 * plan the student has confirmed so far, as the backend would.
 */
import type { PlanChangePreviewRequest, RoadmapResponse } from '../api/generated/contract.ts'
import type { Draft } from './fixtures.ts'
import { fixtures, SELECTOR_STUDENT_ID } from './fixtures.ts'
import { type Routes } from './api.ts'
import { HEALTHY, jsonResponse } from './http.ts'

export const SELECTOR_STUDENT = `/api/v1/students/${SELECTOR_STUDENT_ID}`
export const SELECTOR_URL = `/?student=${SELECTOR_STUDENT_ID}`
export const PREVIEW_PLAN = `${SELECTOR_STUDENT}/plan/changes/preview`
export const CONFIRM_PLAN = `${SELECTOR_STUDENT}/plan/changes/confirm`
export const MATH = 'SYNTHETIC Mathematics minor'
export const STATS = 'SYNTHETIC Statistics minor'
export const PHYSICS = 'SYNTHETIC Physics minor'

/**
 * The confirmed plan: no minor, the mathematics minor, the statistics minor,
 * removed again, the mathematics minor again with SYNR 40 marked completed,
 * and then the health major with that minor.
 */
export type SelectorStage = 'none' | 'math' | 'stats' | 'removed' | 'marked' | 'health'

const ROADMAPS: Readonly<Record<SelectorStage, () => Draft<RoadmapResponse>>> = {
  none: fixtures.selectorRoadmap,
  math: fixtures.selectorRoadmapMath,
  stats: fixtures.selectorRoadmapStats,
  removed: fixtures.selectorRoadmapRemoved,
  marked: fixtures.selectorRoadmapMarked,
  health: fixtures.selectorRoadmapHealth,
}

export interface SelectorWorld {
  readonly routes: Routes
  stage(): SelectorStage
  /** Moves the backend to another state (for example after a write in another tab). */
  setStage(stage: SelectorStage): void
}

export function selectorWorld(initial: SelectorStage = 'none', extra: Routes = {}): SelectorWorld {
  let stage = initial
  const routes: Routes = {
    [`GET ${SELECTOR_STUDENT}`]: fixtures.selectorSnapshot(),
    [`GET ${SELECTOR_STUDENT}/roadmap`]: () => jsonResponse(ROADMAPS[stage]()),
    [`GET ${SELECTOR_STUDENT}/plan/minor-options`]: () => {
      if (stage === 'health') throw new Error('No minor options are scripted for the health major')
      return jsonResponse(stage === 'math' || stage === 'marked' ? fixtures.selectorOptionsMath() : fixtures.selectorOptions())
    },
    'GET /api/v1/citations': fixtures.selectorCitations(),
    'GET /api/v1/universities': fixtures.selectorUniversities(),
    'GET /api/v1/catalogs/*/programs': fixtures.selectorMajors(),
    'GET /api/v1/health': HEALTHY,
    // The local AI advisor's status: Ollama not installed (these fixtures were captured offline).
    'GET /api/v1/health/assistant': fixtures.assistantStatusUnavailable(),
    [`POST ${PREVIEW_PLAN}`]: ({ body }) => {
      const { change } = body as PlanChangePreviewRequest
      switch (change.kind) {
        case 'add_minor':
          return jsonResponse(fixtures.selectorPreviewAdd())
        case 'change_minor':
          return jsonResponse(fixtures.selectorPreviewChange())
        case 'remove_minor':
          return jsonResponse(fixtures.selectorPreviewRemove())
        case 'change_major':
          if (stage === 'marked') return jsonResponse(fixtures.selectorPreviewHealth())
          return jsonResponse(stage === 'stats' ? fixtures.selectorPreviewMajorBlocked() : fixtures.selectorPreviewMajor())
        case 'change_catalog_year':
          throw new Error('No catalog-year change is scripted for the minor-selector student')
      }
    },
    [`POST ${CONFIRM_PLAN}`]: ({ body }) => {
      const { change } = body as PlanChangePreviewRequest
      switch (change.kind) {
        case 'add_minor':
          stage = 'math'
          return jsonResponse(fixtures.selectorOutcomeAdd())
        case 'change_minor':
          stage = 'stats'
          return jsonResponse(fixtures.selectorOutcomeChange())
        case 'remove_minor':
          stage = 'removed'
          return jsonResponse(fixtures.selectorOutcomeRemove())
        case 'change_major':
          if (stage !== 'marked') throw new Error(`No major switch is scripted from the ${stage} stage`)
          stage = 'health'
          return jsonResponse(fixtures.selectorOutcomeHealth())
        default:
          throw new Error(`No confirmation is scripted for ${change.kind}`)
      }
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
