import { useEffect, useState } from 'react'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

export async function apiRequest(path, { token, method = 'GET', json, form, query, signal } = {}) {
  const params = new URLSearchParams(query)
  const headers = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  if (json !== undefined) headers['Content-Type'] = 'application/json'

  const timeout = AbortSignal.timeout(method === 'POST' && path.startsWith('/interviews/') ? 180000 : 30000)
  try {
    const response = await fetch(`/api/v1${path}${params.size ? `?${params}` : ''}`, {
      method,
      headers,
      body: form ? new URLSearchParams(form) : JSON.stringify(json),
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    })
    const payload = await response.json().catch(() => null)
    if (signal?.aborted) throw signal.reason
    if (timeout.aborted) throw timeout.reason

    if (!response.ok) {
      const { detail } = payload || {}
      const message = Array.isArray(detail)
        ? detail.map((item) => item?.loc?.length ? `${item.loc.join('.')} — ${item.msg}` : item?.msg || String(item)).join('. ')
        : detail
      throw new ApiError(typeof message === 'string' ? message : `Request failed with HTTP ${response.status}.`, response.status)
    }

    if (response.status !== 204 && payload === null) {
      throw new ApiError('The API returned an invalid response.')
    }
    return payload
  } catch (error) {
    if (signal?.aborted || error instanceof ApiError) throw error
    if (timeout.aborted) throw new ApiError('The request timed out.')
    throw new ApiError('Could not connect to CodeDefender. Check whether FastAPI is running.')
  }
}

export function useLoad(load) {
  const [result, setResult] = useState({})
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResult({ load, attempt, data })
      })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ load, attempt, error })
      })
    return () => controller.abort()
  }, [load, attempt])

  const current = result.load === load && result.attempt === attempt
  return {
    data: current ? result.data : undefined,
    error: current ? result.error : undefined,
    reload: () => setAttempt((value) => value + 1),
  }
}
