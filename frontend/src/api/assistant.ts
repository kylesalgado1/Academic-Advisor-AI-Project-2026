/**
 * Whether the optional local AI advisor can be used now (`GET /api/v1/health/assistant`).
 *
 * The backend asks the local Ollama service two cheap questions (its version
 * and its installed models) within a few seconds; it never loads or downloads a
 * model. `unavailable` and `off` are ordinary states of an optional feature,
 * never errors: the roadmap, setup, and every course and plan change work
 * without it, and the advisor still answers from verified facts.
 */
import type { AssistantStatusResponse } from './generated/contract.ts'
import { apiRequest } from './http.ts'

export interface AssistantStatusOptions {
  /** Ask Ollama again now instead of the backend's recent answer. */
  readonly refresh?: boolean
  readonly signal?: AbortSignal
}

export function getAssistantStatus({ refresh = false, signal }: AssistantStatusOptions = {}): Promise<AssistantStatusResponse> {
  return apiRequest('get', '/api/v1/health/assistant', {
    queryParams: refresh ? { refresh: true } : {},
    signal,
  })
}
