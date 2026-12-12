import { useCallback, useState } from 'react'
import { useLoad } from './api'
import { LoadStatus, Metrics, Notice, RouteLink, Rubric, TextList, useAction } from './components'

function StudyPlan({ items }) {
  return (
    <section>
      <h2>Your personalized study plan</h2>
      {items?.length ? (
        <div className="stack">
          {items.map((item, index) => (
            <article className="card" key={index}>
              <h3>{typeof item === 'string' ? item : item.topic || item.title || 'Practice topic'}</h3>
              {typeof item !== 'string' && (
                <>
                  {item.priority && <p className="muted capitalize">{item.priority} priority</p>}
                  {item.reason && <p className="prose">{item.reason}</p>}
                  {item.learning_actions?.length > 0 && <><h4>Learning actions</h4><TextList items={item.learning_actions} /></>}
                  {item.practice_task && <><h4>Practice task</h4><p className="prose">{item.practice_task}</p></>}
                  {item.success_criterion && <><h4>Success criterion</h4><p className="prose">{item.success_criterion}</p></>}
                </>
              )}
            </article>
          ))}
        </div>
      ) : <p className="muted">No study-plan items were returned.</p>}
    </section>
  )
}

export function StudyReport({ request, sessionId }) {
  const [updated, setUpdated] = useState(null)
  const action = useAction()
  const path = `/interviews/${sessionId}/report`
  const load = useCallback((signal) => sessionId ? request(path, { method: 'POST', signal }) : Promise.resolve(null), [request, path, sessionId])
  const { data, error, reload } = useLoad(load)
  const report = updated || data

  function regenerate() {
    action.run(async (signal) => {
      setUpdated(await request(path, { method: 'POST', query: { regenerate: true }, signal }))
    })
  }

  if (!sessionId) return (
    <>
      <Notice>Choose a completed interview from your history to view its study report.</Notice>
      <RouteLink className="button" to="/history">Open interview history</RouteLink>
    </>
  )
  if (!report) return (
    <>
      <LoadStatus error={error} retry={reload} message="Loading your study report…" />
      {error && <RouteLink className="button" to="/history">Back to interview history</RouteLink>}
    </>
  )

  return (
    <>
      <p className="lede">{report.repository_url}</p>
      <div className="row">
        <h2>Your interview performance</h2>
        <button disabled={action.pending} onClick={regenerate}>{action.pending ? 'Regenerating…' : 'Regenerate report'}</button>
      </div>
      {action.error && <Notice error>{action.error.message}</Notice>}
      <Metrics items={[
        ['Overall score', report.overall_score == null ? 'Unavailable' : `${report.overall_score}/5`],
        ['Questions answered', report.questions_answered],
        ['Session ID', report.session_id],
      ]} />
      {report.report_generated_at && (
        <p className="muted">Generated <time dateTime={report.report_generated_at}>{new Date(report.report_generated_at).toLocaleString()}</time></p>
      )}
      <section className="card">
        <h2>Interview summary</h2>
        <p className="prose">{report.summary || 'No summary was returned.'}</p>
      </section>
      <Rubric scores={report.rubric_averages} average />
      <section className="card columns">
        <div><h2>Your strengths</h2><TextList items={report.strengths} empty="No strengths were returned." /></div>
        <div><h2>Areas to improve</h2><TextList items={report.development_areas} empty="No development areas were returned." /></div>
      </section>
      <StudyPlan items={report.study_plan} />
      {report.evaluation_limitations && (
        <section className="card"><h2>Evaluation limitations</h2><p className="prose">{report.evaluation_limitations}</p></section>
      )}
      <div className="actions">
        <RouteLink className="button" to="/history">Back to interview history</RouteLink>
        <RouteLink className="button primary" to="/new_interview">Start another interview</RouteLink>
      </div>
    </>
  )
}
