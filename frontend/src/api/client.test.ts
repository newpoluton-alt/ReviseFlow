import { describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  ReviseFlowApiClient,
  getSessionAccessToken,
  normalizeBaseUrl,
} from './client'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: vi.fn().mockResolvedValue(body),
    text: vi.fn().mockResolvedValue(JSON.stringify(body)),
  } as unknown as Response
}

describe('ReviseFlowApiClient', () => {
  it('continues without a token when browser storage is missing or blocked', () => {
    const originalDescriptor = Object.getOwnPropertyDescriptor(window, 'sessionStorage')

    Object.defineProperty(window, 'sessionStorage', {
      configurable: true,
      value: undefined,
    })
    expect(getSessionAccessToken()).toBeUndefined()

    Object.defineProperty(window, 'sessionStorage', {
      configurable: true,
      get: () => {
        throw new DOMException('Blocked', 'SecurityError')
      },
    })
    expect(getSessionAccessToken()).toBeUndefined()

    if (originalDescriptor) {
      Object.defineProperty(window, 'sessionStorage', originalDescriptor)
    } else {
      Reflect.deleteProperty(window, 'sessionStorage')
    }
  })

  it('normalizes host-only and already-versioned API URLs', () => {
    expect(normalizeBaseUrl('http://localhost:8000')).toBe('http://localhost:8000/api/v1')
    expect(normalizeBaseUrl('/api/v1/')).toBe('/api/v1')
    expect(normalizeBaseUrl()).toBe('/api/v1')
  })

  it('uses the versioned datasets route and unwraps list items', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse({
        items: [{ id: 'ds_1', name: 'customers.csv' }],
      }),
    )
    const client = new ReviseFlowApiClient({
      baseUrl: 'http://localhost:8000',
      fetchImpl: fetchImpl as typeof fetch,
    })

    const datasets = await client.listDatasets()

    expect(fetchImpl).toHaveBeenCalledWith(
      'http://localhost:8000/api/v1/datasets',
      expect.objectContaining({
        headers: expect.objectContaining({ Accept: 'application/json' }),
      }),
    )
    expect(datasets).toEqual([{ id: 'ds_1', name: 'customers.csv' }])
  })

  it('preserves structured API error details', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      jsonResponse({ detail: 'Dataset not found' }, 404),
    )
    const client = new ReviseFlowApiClient({
      fetchImpl: fetchImpl as typeof fetch,
    })

    await expect(client.getReviewWorkspace('missing')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      details: { detail: 'Dataset not found' },
    } satisfies Partial<ApiError>)
  })

  it('injects bearer tokens through a configurable provider', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({ items: [] }))
    const client = new ReviseFlowApiClient({
      fetchImpl: fetchImpl as typeof fetch,
      getAccessToken: () => 'oidc-access-token',
    })

    await client.listDatasets()

    expect(fetchImpl).toHaveBeenCalledWith(
      '/api/v1/datasets',
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: 'Bearer oidc-access-token',
        }),
      }),
    )
  })

  it('uses the long timeout budget for upload analysis', async () => {
    vi.useFakeTimers()
    let requestSignal: AbortSignal | undefined
    const fetchImpl = vi.fn().mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          requestSignal = init?.signal as AbortSignal
          requestSignal.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        }),
    )
    const client = new ReviseFlowApiClient({
      fetchImpl: fetchImpl as typeof fetch,
      timeoutMs: 5,
      longRequestTimeoutMs: 25,
    })

    const request = client.uploadDataset(new File(['email\nhello@example.com'], 'small.csv'))
    const rejection = expect(request).rejects.toMatchObject({
      message: 'The API request timed out',
    })
    await vi.advanceTimersByTimeAsync(6)
    expect(requestSignal?.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(19)
    await rejection
    vi.useRealTimers()
  })

  it('translates export timeouts into a consistent API error', async () => {
    vi.useFakeTimers()
    const fetchImpl = vi.fn().mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        }),
    )
    const client = new ReviseFlowApiClient({
      fetchImpl: fetchImpl as typeof fetch,
      longRequestTimeoutMs: 25,
    })

    const request = client.exportDataset('ds_1')
    const rejection = expect(request).rejects.toMatchObject({
      name: 'ApiError',
      message: 'The export request timed out',
      status: 0,
    })
    await vi.advanceTimersByTimeAsync(25)
    await rejection
    vi.useRealTimers()
  })
})
