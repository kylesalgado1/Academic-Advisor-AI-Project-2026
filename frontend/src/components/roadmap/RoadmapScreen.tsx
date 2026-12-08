import { useQuery } from '@tanstack/react-query'
import { type ReactElement, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { DisplayStatus, OnboardingSnapshotModel, RoadmapFilter } from '../../api/generated/contract.ts'
import { startOrResumeOnboarding } from '../../api/students.ts'
import { REDUCED_MOTION_QUERY, useMediaQuery, WIDE_LAYOUT_QUERY } from '../../hooks/useMediaQuery.ts'
import { type AppLocation, navigate, type ViewMode } from '../../state/location.ts'
import { useStudentWrite } from '../../state/mutations.ts'
import { roadmapQuery } from '../../state/queries.ts'
import { ErrorNotice, LoadingNotice } from '../common/Notices.tsx'
import { SegmentedControl, type SegmentedOption } from '../common/SegmentedControl.tsx'
import { BUTTON } from '../common/styles.ts'
import { AdvisorPane } from '../advisor/AdvisorPane.tsx'
import { StatusLegend } from '../status/StatusLegend.tsx'
import { BranchGlyph } from './BranchGlyph.tsx'
import { CourseDetailsPane, type TitleFocus } from './CourseDetailsPane.tsx'
import { highlightedEdgeKeys } from './graph/flowElements.ts'
import { buildRequisites } from './graph/requisites.ts'
import { PlanBar } from './PlanBar.tsx'
import { ProgressPanel } from './ProgressPanel.tsx'
import { LatestUpdate } from './LatestUpdate.tsx'
import { emphasisFor, PATHWAY_LABELS, pathwayOptions } from './pathways.ts'
import { RoadmapCanvas } from './RoadmapCanvas.tsx'
import { useLatestUpdate } from './useLatestUpdate.ts'

const VIEW_OPTIONS: readonly SegmentedOption<ViewMode>[] = [
  {
    value: 'rectangle',
    label: 'Rectangle',
    icon: (
      <svg aria-hidden="true" viewBox="0 0 20 20" className="size-4">
        <rect x="3" y="5" width="14" height="10" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
      </svg>
    ),
  },
  {
    value: 'circle',
    label: 'Circle',
    icon: (
      <svg aria-hidden="true" viewBox="0 0 20 20" className="size-4">
        <circle cx="10" cy="10" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />
      </svg>
    ),
  },
]

interface RoadmapScreenProps {
  readonly snapshot: OnboardingSnapshotModel
  readonly location: AppLocation
  /**
   * The student just finished setup: the roadmap fades in and its first
   * drawing appears column by column (never with reduced motion, on a
   * reload, or when coming back from settings).
   */
  readonly intro?: boolean
}

/**
 * The returning student's roadmap: plan, view switch, legend, the latest
 * roadmap update, the course area, the collapsible course details, and audit
 * progress. View, highlight, and selection live in the URL; everything about
 * the student comes from the backend, so switching views or reloading never
 * loses student state.
 */
export function RoadmapScreen({ snapshot, location, intro = false }: RoadmapScreenProps): ReactElement {
  const studentId = snapshot.student_id
  const roadmap = useQuery(roadmapQuery(studentId))
  const isWide = useMediaQuery(WIDE_LAYOUT_QUERY)
  const reducedMotion = useMediaQuery(REDUCED_MOTION_QUERY)
  const [detailsOpen, setDetailsOpen] = useState(() => isWide || location.courseId !== null)
  const detailsHeadingRef = useRef<HTMLHeadingElement>(null)
  const screenHeadingRef = useRef<HTMLHeadingElement>(null)
  const edit = useStudentWrite(studentId, () => startOrResumeOnboarding(studentId))

  useEffect(() => {
    screenHeadingRef.current?.focus()
  }, [])

  const data = roadmap.data
  const options = useMemo<SegmentedOption<RoadmapFilter>[]>(
    () =>
      (data === undefined ? [] : pathwayOptions(data)).map(({ value, label, branch }) => ({
        value,
        label,
        icon: branch === null ? undefined : <BranchGlyph branch={branch} />,
      })),
    [data],
  )
  // A highlight the plan does not support (for example "minor" without a minor) shows everything.
  const pathway = options.some((option) => option.value === location.pathway) ? location.pathway : 'all'
  const emphasis = useMemo(() => emphasisFor(data?.pathways.find((view) => view.filter === pathway)), [data, pathway])
  const highlightedEdges = useMemo(
    () => (data === undefined ? null : highlightedEdgeKeys(data.pathways, pathway)),
    [data, pathway],
  )
  const select = useCallback(
    (courseId: number) => {
      navigate({ courseId }, { replace: true })
      setDetailsOpen(true)
      if (!isWide) {
        requestAnimationFrame(() => detailsHeadingRef.current?.scrollIntoView?.({ block: 'start' }))
      }
    },
    [isWide],
  )
  // Choosing a course outside the graph (a missing prerequisite, the latest update) selects it,
  // shows it in the graph, and moves the keyboard to its details.
  const [titleFocus, setTitleFocus] = useState<TitleFocus | null>(null)
  const showCourse = useCallback(
    (courseId: number) => {
      select(courseId)
      setTitleFocus((previous) => ({ courseId, request: (previous?.request ?? 0) + 1 }))
    },
    [select],
  )
  const latest = useLatestUpdate(data?.roadmap.nodes ?? null)
  const indexes = useMemo(() => {
    if (data === undefined) return null
    const counts: Partial<Record<DisplayStatus, number>> = {}
    for (const node of data.roadmap.nodes) counts[node.status] = (counts[node.status] ?? 0) + 1
    return {
      counts,
      nodes: new Map(data.roadmap.nodes.map((node) => [node.course_id, node])),
      states: new Map(data.courses.map((state) => [state.course_id, state])),
      codes: new Map(data.roadmap.nodes.map((node) => [node.course_id, node.course_code])),
      ids: new Map(data.roadmap.nodes.map((node) => [node.course_code, node.course_id])),
      requisites: buildRequisites(data.roadmap.nodes, data.roadmap.edges),
    }
  }, [data])

  const selectedNode = location.courseId === null ? undefined : indexes?.nodes.get(location.courseId)
  const selectedCourse = useMemo(
    () => (selectedNode === undefined ? null : { courseId: selectedNode.course_id, code: selectedNode.course_code, status: selectedNode.status }),
    [selectedNode],
  )

  const header = (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <h2 ref={screenHeadingRef} tabIndex={-1} className="text-2xl font-semibold text-slate-950 focus:outline-none">
        Your roadmap
      </h2>
      <button
        type="button"
        className={BUTTON}
        aria-disabled={edit.isPending}
        onClick={() => {
          if (edit.isPending) return
          edit.mutate(undefined, { onSuccess: () => navigate({ screen: 'settings' }) })
        }}
      >
        {snapshot.state === 'editing' ? 'Continue editing starting point & history' : 'Edit starting point & history'}
      </button>
    </div>
  )

  if (data === undefined || indexes === null) {
    return (
      <div className="space-y-4">
        {header}
        {roadmap.isError ? (
          <ErrorNotice
            error={roadmap.error}
            title="Your roadmap could not be loaded"
            onRetry={() => void roadmap.refetch()}
            retrying={roadmap.isFetching}
          />
        ) : (
          <LoadingNotice label="Loading your roadmap…" />
        )}
      </div>
    )
  }

  return (
    <div className={`space-y-4 ${intro && !reducedMotion ? 'roadmap-arrive' : ''}`} data-arrival={intro ? 'setup' : undefined}>
      {header}
      {edit.isError && <ErrorNotice error={edit.error} title="Editing could not be started" />}
      {roadmap.isError && (
        <ErrorNotice
          error={roadmap.error}
          title="Your roadmap could not be refreshed; showing the last loaded version"
          onRetry={() => void roadmap.refetch()}
          retrying={roadmap.isFetching}
        />
      )}
      <PlanBar studentId={studentId} plan={data.plan} progress={data.progress} progressVersion={data.progress_version} />
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <SegmentedControl
          legend="Roadmap view"
          options={VIEW_OPTIONS}
          value={location.view}
          onChange={(view) => navigate({ view }, { replace: true })}
        />
        {options.length > 1 && (
          <SegmentedControl
            legend="Highlight"
            options={options}
            value={pathway}
            onChange={(value) => navigate({ pathway: value }, { replace: true })}
          />
        )}
        {roadmap.isFetching && (
          <p role="status" className="text-sm text-slate-600">
            Updating…
          </p>
        )}
      </div>
      <StatusLegend counts={indexes.counts} />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <RoadmapCanvas
          mode={location.view}
          plan={data.plan}
          nodes={data.roadmap.nodes}
          edges={data.roadmap.edges}
          diagnostics={data.roadmap.diagnostics}
          selectedCourseId={location.courseId}
          onSelect={select}
          emphasis={emphasis}
          highlightedEdges={highlightedEdges}
          highlightLabel={pathway === 'all' ? null : (PATHWAY_LABELS[pathway] ?? pathway)}
          intro={intro}
        />
        <aside aria-label="Course details and progress" className="space-y-4">
          <CourseDetailsPane
            ref={detailsHeadingRef}
            studentId={studentId}
            progressVersion={data.progress_version}
            expanded={detailsOpen}
            onToggle={() => setDetailsOpen((open) => !open)}
            courseId={location.courseId}
            node={location.courseId === null ? undefined : indexes.nodes.get(location.courseId)}
            state={location.courseId === null ? undefined : indexes.states.get(location.courseId)}
            edges={data.roadmap.edges}
            requisites={location.courseId === null ? undefined : indexes.requisites.get(location.courseId)}
            codes={indexes.codes}
            nodes={indexes.nodes}
            onClear={() => navigate({ courseId: null }, { replace: true })}
            onShowCourse={showCourse}
            titleFocus={titleFocus}
          />
          {/* Below the details: its arrival never moves the graph, the controls, or the details. */}
          {latest.update !== null && (
            <LatestUpdate
              update={latest.update}
              onShow={showCourse}
              onDismiss={() => {
                latest.dismiss()
                screenHeadingRef.current?.focus()
              }}
            />
          )}
          <AdvisorPane
            studentId={studentId}
            course={selectedCourse}
            onShowCourse={showCourse}
            courseIds={indexes.ids}
            progressVersion={data.progress_version}
          />
          <ProgressPanel progress={data.progress} check={data.check} />
        </aside>
      </div>
    </div>
  )
}
