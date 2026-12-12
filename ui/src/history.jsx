import { useCallback, useState } from 'react'
import { useLoad } from './api'
import { LoadStatus, Metrics, Notice, RouteLink, useAction } from './components'

function SessionRow({ item, children }) {
  const completed = item.status === 'completed'
  const repository = item.owner && item.repo_name ? `${item.owner}/${item.repo_name}` : item.repository_url

  return (
    <article className="card session">
      <div className="row">
        <div>
          <h3>{repository}</h3>
          <p className="muted capitalize">{item.difficulty} · {item.focus}</p>
        </div>
        <div className="actions">
          <span className={completed ? 'status complete' : 'status'}>{completed ? 'Completed' : 'In progress'}</span>
          <span className="muted">{item.questions_answered}/{item.max_questions} answered</span>
          <RouteLink className="button" to={`${completed ? '/report' : '/interview'}?session=${item.session_id}`}>
            {completed ? 'View report' : 'Resume'}
          </RouteLink>
          {children}
        </div>
      </div>
    </article>
  )
}

export function Dashboard({ request }) {
  const load = useCallback((signal) => Promise.all([
    request('/interviews', { query: { page_size: 5 }, signal }),
    request('/interviews', { query: { page_size: 1, status: 'completed' }, signal }),
    request('/interviews', { query: { page_size: 1, status: 'in_progress' }, signal }),
  ]), [request])
  const { data, error, reload } = useLoad(load)

  return (
    <>
      <p className="lede">Track your interview practice and continue working on your repositories.</p>
      {data ? (
        <Metrics items={[
          ['Total interviews', data[0].total],
          ['Completed', data[1].total],
          ['In progress', data[2].total],
          ['Answers in last five interviews', data[0].items.reduce((count, item) => count + item.questions_answered, 0)],
        ]} />
      ) : <LoadStatus error={error} retry={reload} />}
      <section>
        <div className="row">
          <h2>Recent interviews</h2>
          <RouteLink className="button primary" to="/new_interview">New interview</RouteLink>
        </div>
        {data && (data[0].items.length ? (
          <div className="stack">{data[0].items.map((item) => <SessionRow key={item.session_id} item={item} />)}</div>
        ) : <Notice>No interviews yet. Start with a public Python repository.</Notice>)}
      </section>
    </>
  )
}

export function HistoryPage({ request }) {
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState(null)
  const [deleted, setDeleted] = useState(false)
  const action = useAction()
  const load = useCallback((signal) => request('/interviews', {
    query: status ? { page, page_size: 10, status } : { page, page_size: 10 },
    signal,
  }), [request, page, status])
  const { data, error, reload } = useLoad(load)

  function changePage(next) {
    setSelected(null)
    setPage(next)
  }

  function remove() {
    action.run(async (signal) => {
      await request(`/interviews/${selected.session_id}`, { method: 'DELETE', signal })
      setSelected(null)
      setDeleted(true)
      if (data.items.length === 1 && page > 1) setPage(page - 1)
      else reload()
    })
  }

  return (
    <>
      <p className="lede">Review and manage your saved interview sessions.</p>
      <div className="actions filters">
        <label>
          Filter by status
          <select value={status} disabled={action.pending} onChange={(event) => { changePage(1); setStatus(event.target.value) }}>
            <option value="">All</option>
            <option value="in_progress">In progress</option>
            <option value="completed">Completed</option>
          </select>
        </label>
        <button disabled={action.pending} onClick={() => { changePage(1); reload() }}>Refresh history</button>
      </div>
      {deleted && <Notice>Interview deleted.</Notice>}
      {selected && (
        <div className="card">
          <p>Delete this interview and its saved answers?</p>
          {action.error && <Notice error>{action.error.message}</Notice>}
          <div className="actions">
            <button className="danger" disabled={action.pending} onClick={remove}>{action.pending ? 'Deleting…' : 'Confirm delete'}</button>
            <button disabled={action.pending} onClick={() => setSelected(null)}>Cancel</button>
          </div>
        </div>
      )}
      {data ? (
        <>
          <p className="muted">{data.total} matching sessions</p>
          {data.items.length ? (
            <div className="stack">
              {data.items.map((item) => (
                <SessionRow key={item.session_id} item={item}>
                  <button className="text-button" disabled={action.pending} onClick={() => {
                    setDeleted(false)
                    action.clearError()
                    setSelected(item)
                  }}>Delete</button>
                </SessionRow>
              ))}
            </div>
          ) : <Notice>No sessions found for this filter.</Notice>}
          <div className="row pagination">
            <button disabled={page <= 1 || action.pending} onClick={() => changePage(page - 1)}>Previous</button>
            <span>Page {page} of {Math.max(data.total_pages, 1)}</span>
            <button disabled={page >= data.total_pages || action.pending} onClick={() => changePage(page + 1)}>Next</button>
          </div>
        </>
      ) : <LoadStatus error={error} retry={reload} />}
    </>
  )
}
