/**
 * The optional advisor: explanations and uncommitted chat proposals.
 *
 * Read-only on the server. A question returns verified facts, open questions,
 * cited catalog quotes, and, only when it passed the citation and status checks,
 * the local model's wording. A request ("I completed CSC 15") returns a proposal
 * that is never applied (`committed` is always false). Ollama is optional: when
 * it is missing the answer still arrives, with `narrative_status` saying why.
 */
import type { AdvisorReplyResponse } from './generated/contract.ts'
import { apiRequest } from './http.ts'

/**
 * Time limit of one advisor request. The backend bounds each local-model call by
 * `OLLAMA_CHAT_TIMEOUT_SECONDS` (60 s by default) and makes at most two of them
 * (reading a request, then wording an answer), so allow for both.
 */
export const ADVISOR_TIMEOUT_MS = 150_000

export function sendAdvisorMessage(
  studentId: number,
  message: string,
  courseId: number | null,
  signal?: AbortSignal,
): Promise<AdvisorReplyResponse> {
  return apiRequest('post', '/api/v1/students/{student_id}/advisor/messages', {
    pathParams: { student_id: studentId },
    body: courseId === null ? { message } : { message, course_id: courseId },
    signal,
    timeoutMs: ADVISOR_TIMEOUT_MS,
  })
}
