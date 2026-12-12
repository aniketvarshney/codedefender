import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { apiRequest, useLoad } from './api'
import { LoadStatus, Notice, RouteLink, useAction } from './components'
import { Dashboard, HistoryPage } from './history'
import { Interview, NewInterview } from './interviews'
import { StudyReport } from './report'
import './styles.css'

const storageKey = 'codedefender.access_token'
const pages = new Map([
  ['/', ['Dashboard', Dashboard]],
  ['/new_interview', ['New interview', NewInterview]],
  ['/interview', ['Interview workspace', Interview]],
  ['/history', ['Interview history', HistoryPage]],
  ['/report', ['Study report', StudyReport]],
])

function readToken() {
  try {
    return sessionStorage.getItem(storageKey)
  } catch {
    return null
  }
}

function storeToken(token) {
  try {
    if (token) sessionStorage.setItem(storageKey, token)
    else sessionStorage.removeItem(storageKey)
  } catch {
    // Authentication works in memory when browser storage is unavailable.
  }
}

function readRoute() {
  const path = window.location.pathname.replace(/\/$/, '') || '/'
  const id = new URLSearchParams(window.location.search).get('session')
  const sessionPage = path === '/interview' || path === '/report'
  const validId = /^[1-9]\d{0,18}$/.test(id) && BigInt(id) < 2n ** 63n
  return { path, sessionId: sessionPage && validId ? id : null }
}

function Login({ onSignIn, notice }) {
  const [register, setRegister] = useState(false)
  const action = useAction()

  function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const email = fields.get('email').trim()
    const password = fields.get('password')
    action.run(async (signal) => {
      if (register) await apiRequest('/auth/register', { method: 'POST', json: { email, password }, signal })
      const data = await apiRequest('/auth/token', { method: 'POST', form: { username: email, password }, signal })
      if (!data.access_token) throw new Error('The API did not return an access token.')
      onSignIn(data.access_token)
    })
  }

  return (
    <main className="login-shell">
      <div className="login card">
        <Brand />
        <h1>{register ? 'Create your account' : 'Sign in'}</h1>
        <p className="muted">Practice technical interviews using code from your public GitHub repositories.</p>
        {notice && <Notice>{notice}</Notice>}
        <form onSubmit={submit}>
          <label>Email address<input name="email" type="email" autoComplete="email" placeholder="you@example.com" required /></label>
          <label>
            Password
            <input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={register ? 8 : undefined} maxLength={register ? 128 : undefined} />
          </label>
          {action.error && <Notice error>{action.error.message}</Notice>}
          <button className="primary" disabled={action.pending}>{action.pending ? 'Please wait…' : register ? 'Create account' : 'Sign in'}</button>
        </form>
        <button className="text-button" disabled={action.pending} onClick={() => {
          action.clearError()
          setRegister(!register)
        }}>
          {register ? 'Back to sign in' : 'Create an account'}
        </button>
      </div>
    </main>
  )
}

function Brand() {
  return <div className="brand"><span aria-hidden="true">🛡️</span> CodeDefender</div>
}

function App() {
  const [token, setToken] = useState(readToken)
  const currentToken = useRef(token)
  const [notice, setNotice] = useState('')
  const [route, setRoute] = useState(readRoute)
  const [recent, setRecent] = useState({})

  const signOut = useCallback((message = '') => {
    currentToken.current = null
    storeToken(null)
    setToken(null)
    setRecent({})
    setNotice(message)
  }, [])

  const request = useCallback(async (path, options) => {
    try {
      return await apiRequest(path, { ...options, token })
    } catch (error) {
      if (error.status === 401 && currentToken.current === token && !options?.signal?.aborted) {
        signOut('Your session expired. Please sign in again.')
      }
      throw error
    }
  }, [token, signOut])

  const loadUser = useCallback((signal) => token ? request('/auth/me', { signal }) : Promise.resolve(null), [token, request])
  const user = useLoad(loadUser)

  const updateRoute = useCallback(() => {
    const next = readRoute()
    setRoute(next)
    if (next.sessionId) setRecent((previous) => ({ ...previous, [next.path]: next.sessionId }))
  }, [])

  useEffect(() => {
    window.addEventListener('popstate', updateRoute)
    updateRoute()
    return () => window.removeEventListener('popstate', updateRoute)
  }, [updateRoute])

  const navigate = useCallback((url, replace = false) => {
    if (url === window.location.pathname + window.location.search) return
    if (replace) window.history.replaceState(null, '', url)
    else window.history.pushState(null, '', url)
    updateRoute()
    window.scrollTo(0, 0)
  }, [updateRoute])

  function followLink(event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const link = event.target.closest('a[data-route]')
    if (!link) return
    event.preventDefault()
    navigate(link.getAttribute('href'))
  }

  function signIn(nextToken) {
    currentToken.current = nextToken
    storeToken(nextToken)
    setToken(nextToken)
    setNotice('')
  }

  if (!token) return <Login onSignIn={signIn} notice={notice} />
  if (!user.data) return <main className="content"><LoadStatus error={user.error} retry={user.reload} message="Verifying your session…" /></main>

  const { path, sessionId } = route
  const [title, Page] = pages.get(path) || ['Page not found']

  return (
    <div className="workspace" onClick={followLink}>
      <aside className="sidebar">
        <Brand />
        <nav aria-label="Workspace">
          {Array.from(pages, ([url, [label]]) => (
            <RouteLink key={url} to={recent[url] ? `${url}?session=${recent[url]}` : url} aria-current={url === path ? 'page' : undefined}>{label}</RouteLink>
          ))}
        </nav>
        <div className="account">
          <p className="muted">{user.data.email}</p>
          <button onClick={() => {
            signOut()
            navigate('/', true)
          }}>Sign out</button>
        </div>
      </aside>
      <main className="content">
        <h1>{title}</h1>
        {Page ? <Page key={`${path}:${sessionId}`} request={request} navigate={navigate} sessionId={sessionId} /> : <RouteLink to="/">Back to dashboard</RouteLink>}
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
