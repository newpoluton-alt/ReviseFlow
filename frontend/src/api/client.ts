import type {
  DatasetSummary,
  DecisionPayload,
  DecisionResponse,
  ReviewWorkspace,
  RollbackPayload,
  UploadResponse,
} from '../types'

const DEFAULT_TIMEOUT_MS = 4_000
const DEFAULT_LONG_REQUEST_TIMEOUT_MS = 120_000

export class ApiError extends Error {
  readonly status: number
  readonly details?: unknown

  constructor(message: string, status = 0, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

function normalizeBaseUrl(value?: string): string {
  const trimmed = value?.trim().replace(/\/+$/, '')
  if (!trimmed) return '/api/v1'
  if (trimmed.endsWith('/api/v1')) return trimmed
  return `${trimmed}/api/v1`
}

export interface ApiClientOptions {
  baseUrl?: string
  timeoutMs?: number
  longRequestTimeoutMs?: number
  fetchImpl?: typeof fetch
  getAccessToken?: () => string | undefined | Promise<string | undefined>
}

export class ReviseFlowApiClient {
  private readonly baseUrl: string
  private readonly timeoutMs: number
  private readonly longRequestTimeoutMs: number
  private readonly fetchImpl: typeof fetch
  private readonly getAccessToken?: ApiClientOptions['getAccessToken']

  constructor(options: ApiClientOptions = {}) {
    this.baseUrl = normalizeBaseUrl(options.baseUrl)
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS
    this.longRequestTimeoutMs = options.longRequestTimeoutMs ?? DEFAULT_LONG_REQUEST_TIMEOUT_MS
    this.fetchImpl = options.fetchImpl ?? fetch
    this.getAccessToken = options.getAccessToken
  }

  private async request<T>(
    path: string,
    init?: RequestInit,
    timeoutMs = this.timeoutMs,
  ): Promise<T> {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), timeoutMs)

    try {
      const accessToken = await this.getAccessToken?.()
      const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        ...init,
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
          ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
          ...init?.headers,
        },
      })

      if (!response.ok) {
        let details: unknown
        try {
          details = await response.json()
        } catch {
          details = await response.text()
        }
        throw new ApiError(`API request failed with status ${response.status}`, response.status, details)
      }

      if (response.status === 204) return undefined as T
      return (await response.json()) as T
    } catch (error) {
      if (error instanceof ApiError) throw error
      if (error instanceof DOMException && error.name === 'AbortError') {
        throw new ApiError('The API request timed out')
      }
      throw new ApiError(error instanceof Error ? error.message : 'Unable to reach the API')
    } finally {
      window.clearTimeout(timer)
    }
  }

  async listDatasets(): Promise<DatasetSummary[]> {
    const response = await this.request<{ items: DatasetSummary[] }>('/datasets')
    return response.items
  }

  getReviewWorkspace(datasetId: string): Promise<ReviewWorkspace> {
    return this.request<ReviewWorkspace>(`/datasets/${encodeURIComponent(datasetId)}/review`)
  }

  uploadDataset(file: File): Promise<UploadResponse> {
    const form = new FormData()
    form.append('file', file)
    return this.request<UploadResponse>(
      '/datasets',
      {
        method: 'POST',
        body: form,
      },
      this.longRequestTimeoutMs,
    )
  }

  acceptChanges(datasetId: string, payload: DecisionPayload): Promise<DecisionResponse> {
    return this.request<DecisionResponse>(
      `/datasets/${encodeURIComponent(datasetId)}/changes/accept`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  }

  rejectChanges(datasetId: string, payload: DecisionPayload): Promise<DecisionResponse> {
    return this.request<DecisionResponse>(
      `/datasets/${encodeURIComponent(datasetId)}/changes/reject`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  }

  rollback(datasetId: string, payload: RollbackPayload): Promise<ReviewWorkspace> {
    return this.request<ReviewWorkspace>(`/datasets/${encodeURIComponent(datasetId)}/rollback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  }

  async exportDataset(datasetId: string): Promise<Blob> {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), this.longRequestTimeoutMs)
    try {
      const accessToken = await this.getAccessToken?.()
      const response = await this.fetchImpl(
        `${this.baseUrl}/datasets/${encodeURIComponent(datasetId)}/export`,
        {
          signal: controller.signal,
          headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : undefined,
        },
      )
      if (!response.ok) {
        let details: unknown
        try {
          details = await response.json()
        } catch {
          details = await response.text()
        }
        throw new ApiError('Export failed', response.status, details)
      }
      return await response.blob()
    } catch (error) {
      if (error instanceof ApiError) throw error
      if (error instanceof DOMException && error.name === 'AbortError') {
        throw new ApiError('The export request timed out')
      }
      throw new ApiError(error instanceof Error ? error.message : 'Unable to reach the API')
    } finally {
      window.clearTimeout(timer)
    }
  }
}

const configuredApiBase =
  typeof import.meta !== 'undefined' ? import.meta.env.VITE_API_BASE_URL : undefined

export function getSessionAccessToken() {
  if (typeof window === 'undefined') return undefined
  try {
    return window.sessionStorage?.getItem('reviseflow.access_token') ?? undefined
  } catch {
    // Storage can be unavailable in hardened/embedded browser contexts.
    // Anonymous development APIs should still be reachable in that case.
    return undefined
  }
}

export const apiClient = new ReviseFlowApiClient({
  baseUrl: configuredApiBase,
  getAccessToken: getSessionAccessToken,
})

export { normalizeBaseUrl }
