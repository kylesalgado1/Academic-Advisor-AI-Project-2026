/**
 * Query keys and query definitions for the backend state the app renders.
 *
 * Every student-specific key starts with `['student', id]`, so one
 * invalidation refreshes the onboarding snapshot, the roadmap (graph,
 * statuses, audit progress), and course details together. Nothing student
 * related is kept only in the browser.
 */
import { type QueryClient, queryOptions } from '@tanstack/react-query'
import { getAssistantStatus } from '../api/assistant.ts'
import { getCitations, listPrograms, listUniversities } from '../api/catalog.ts'
import type { OnboardingSnapshotModel, ProgramKind } from '../api/generated/contract.ts'
import { listMinorOptions } from '../api/plan.ts'
import { getCourseDetail, getRoadmap } from '../api/roadmap.ts'
import { getStudent, listProfiles, listStartingPoints } from '../api/students.ts'

/** Catalog data changes only when a new edition is published. */
const CATALOG_STALE_TIME_MS = 5 * 60_000

export const queryKeys = {
  universities: () => ['catalog', 'universities'] as const,
  programs: (catalogEditionId: number, kind: ProgramKind) => ['catalog', 'programs', catalogEditionId, kind] as const,
  citations: (ids: readonly number[]) => ['catalog', 'citations', ...ids] as const,
  profiles: () => ['profiles'] as const,
  student: (studentId: number) => ['student', studentId] as const,
  snapshot: (studentId: number) => ['student', studentId, 'snapshot'] as const,
  roadmap: (studentId: number) => ['student', studentId, 'roadmap'] as const,
  course: (studentId: number, courseId: number) => ['student', studentId, 'course', courseId] as const,
  startingPoints: (studentId: number) => ['student', studentId, 'starting-points'] as const,
  minorOptions: (studentId: number) => ['student', studentId, 'minor-options'] as const,
  assistantStatus: () => ['assistant', 'status'] as const,
}

/** How long a known local-AI status is shown before it is asked for again. */
const ASSISTANT_STATUS_STALE_TIME_MS = 60_000

/** Whether the optional local AI advisor (Ollama and its models) can be used now. */
export function assistantStatusQuery() {
  return queryOptions({
    queryKey: queryKeys.assistantStatus(),
    queryFn: ({ signal }) => getAssistantStatus({ signal }),
    staleTime: ASSISTANT_STATUS_STALE_TIME_MS,
    refetchOnWindowFocus: false,
  })
}

export function universitiesQuery() {
  return queryOptions({
    queryKey: queryKeys.universities(),
    queryFn: ({ signal }) => listUniversities(signal),
    staleTime: CATALOG_STALE_TIME_MS,
  })
}

export function programsQuery(catalogEditionId: number, kind: ProgramKind) {
  return queryOptions({
    queryKey: queryKeys.programs(catalogEditionId, kind),
    queryFn: ({ signal }) => listPrograms(catalogEditionId, kind, signal),
    staleTime: CATALOG_STALE_TIME_MS,
  })
}

/** Source citations (sorted, deduplicated ids), cached like other catalog data. */
export function citationsQuery(ids: readonly number[]) {
  const sorted = [...new Set(ids)].sort((a, b) => a - b)
  return queryOptions({
    queryKey: queryKeys.citations(sorted),
    queryFn: ({ signal }) => getCitations(sorted, signal),
    staleTime: CATALOG_STALE_TIME_MS,
    enabled: sorted.length > 0,
  })
}

export function profilesQuery() {
  return queryOptions({
    queryKey: queryKeys.profiles(),
    queryFn: ({ signal }) => listProfiles(signal),
  })
}

export function snapshotQuery(studentId: number) {
  return queryOptions({
    queryKey: queryKeys.snapshot(studentId),
    queryFn: ({ signal }) => getStudent(studentId, signal),
  })
}

export function roadmapQuery(studentId: number) {
  return queryOptions({
    queryKey: queryKeys.roadmap(studentId),
    queryFn: ({ signal }) => getRoadmap(studentId, signal),
  })
}

export function courseDetailQuery(studentId: number, courseId: number) {
  return queryOptions({
    queryKey: queryKeys.course(studentId, courseId),
    queryFn: ({ signal }) => getCourseDetail(studentId, courseId, signal),
  })
}

export function startingPointsQuery(studentId: number) {
  return queryOptions({
    queryKey: queryKeys.startingPoints(studentId),
    queryFn: ({ signal }) => listStartingPoints(studentId, signal),
  })
}

/** Minors of the student's catalog year and whether each can be combined with the current plan. */
export function minorOptionsQuery(studentId: number) {
  return queryOptions({
    queryKey: queryKeys.minorOptions(studentId),
    queryFn: ({ signal }) => listMinorOptions(studentId, signal),
  })
}

/**
 * Brings every cached view of a student up to date after a write.
 *
 * Pass the fresh onboarding snapshot a write returned: it is stored at once
 * (so the screen never shows the pre-write answers) and only the other
 * student queries are refetched. Every client of the cache, whichever view
 * or panel it renders, then shows the same backend state.
 */
export async function refreshStudent(
  queryClient: QueryClient,
  studentId: number,
  snapshot?: OnboardingSnapshotModel,
): Promise<void> {
  if (snapshot !== undefined) {
    queryClient.setQueryData(queryKeys.snapshot(studentId), snapshot)
  }
  await Promise.all([
    queryClient.invalidateQueries({
      queryKey: queryKeys.student(studentId),
      predicate: (query) => snapshot === undefined || query.queryKey[2] !== 'snapshot',
    }),
    queryClient.invalidateQueries({ queryKey: queryKeys.profiles() }),
  ])
}
