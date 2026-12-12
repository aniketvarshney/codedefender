import { useEffect, useRef, useState } from 'react'

export function RouteLink({ to, children, className, ...props }) {
  return <a href={to} data-route className={className} {...props}>{children}</a>
}

export function Notice({ children, error = false }) {
  return <p className={error ? 'notice error' : 'notice'} role={error ? 'alert' : 'status'}>{children}</p>
}

export function LoadStatus({ error, retry, message = 'Loading…' }) {
  if (!error) return <Notice>{message}</Notice>
  return (
    <div>
      <Notice error>{error.message}</Notice>
      <button onClick={retry}>Retry</button>
    </div>
  )
}

export function Metrics({ items }) {
  return (
    <dl className="metrics">
      {items.map(([label, value]) => (
        <div className="card" key={label}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  )
}

export function TextList({ items, empty }) {
  if (!items?.length) return empty ? <p className="muted">{empty}</p> : null
  return <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
}

export function Rubric({ scores, average = false }) {
  const dimensions = [
    ['technical_correctness', 'Technical correctness'],
    ['reasoning', 'Reasoning'],
    ['code_specificity', 'Code specificity'],
    ['tradeoff_awareness', 'Trade-off awareness'],
  ].filter(([key]) => typeof scores?.[key] === 'number')

  return (
    <section className="card">
      <h2>Evaluation rubric</h2>
      {dimensions.length ? (
        <div className="columns">
          {dimensions.map(([key, label]) => (
            <label className="score" key={key}>
              <span>{label} <strong>{average ? scores[key].toFixed(2) : scores[key]}/5</strong></span>
              <progress max="5" value={scores[key]} />
            </label>
          ))}
        </div>
      ) : <p className="muted">No rubric scores available.</p>}
    </section>
  )
}

export function Details({ label, data }) {
  return <details><summary>{label}</summary><pre>{JSON.stringify(data, null, 2)}</pre></details>
}

export function useAction() {
  const active = useRef(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => () => active.current?.abort(), [])

  async function run(action, recover) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setPending(true)
    setError(null)
    try {
      await action(controller.signal)
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure)
        await recover?.(controller.signal)
      }
    } finally {
      active.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return { pending, error, run, clearError: () => setError(null) }
}
