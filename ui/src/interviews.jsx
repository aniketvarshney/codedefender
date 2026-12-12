import { useCallback, useEffect, useState } from 'react'
import { useLoad } from './api'
import { Details, LoadStatus, Metrics, Notice, RouteLink, Rubric, TextList, useAction } from './components'

function SelectField({ label, name, values, initial }) {
  return (
    <label>
      {label}
      <select name={name} defaultValue={initial} className="capitalize">
        {values.map((value) => <option key={value}>{value}</option>)}
      </select>
    </label>
  )
}

export function NewInterview({ request, navigate }) {
  const [preview, setPreview] = useState(null)
  const action = useAction()

  function previewRepository(event) {
    event.preventDefault()
    const { github_url, difficulty, focus, max_questions } = Object.fromEntries(new FormData(event.currentTarget))
    setPreview(null)
    action.run(async (signal) => {
      const settings = { github_url: github_url.trim(), difficulty, focus }
      const data = await request('/interviews/preview', { method: 'POST', json: settings, signal })
      setPreview({ data, settings: { ...settings, max_questions: Number(max_questions) } })
    })
  }

  function start() {
    action.run(async (signal) => {
      const data = await request('/interviews/start', { method: 'POST', json: preview.settings, signal })
      if (!data.session_id) throw new Error('The API did not return an interview session ID.')
      navigate(`/interview?session=${data.session_id}`)
    })
  }

  return (
    <>
      <p className="lede">Choose a public GitHub repository for your practice session.</p>
      <form className="card" onSubmit={previewRepository} onChange={() => { setPreview(null); action.clearError() }}>
        <fieldset disabled={action.pending}>
          <label>GitHub repository URL<input name="github_url" type="url" placeholder="https://github.com/owner/repository" required /></label>
          <div className="columns">
            <SelectField label="Difficulty" name="difficulty" values={['junior', 'intermediate', 'advanced']} initial="intermediate" />
            <SelectField label="Interview focus" name="focus" values={['code', 'python', 'backend', 'architecture', 'testing', 'mixed']} initial="mixed" />
          </div>
          <SelectField label="Number of questions" name="max_questions" values={[3, 5, 8, 10]} initial="5" />
          <button className="primary">{action.pending && !preview ? 'Analyzing repository…' : 'Preview repository'}</button>
        </fieldset>
      </form>
      {action.error && <Notice error>{action.error.message}</Notice>}
      {preview && (
        <section className="card">
          <h2>Repository preview</h2>
          <p>{preview.data.repository_url}</p>
          <p className="muted">{preview.data.default_branch} · {preview.data.files_analyzed} files analyzed · Commit {preview.data.commit_sha}</p>
          <Details label="View preview details" data={preview.data} />
          <Metrics items={[
            ['Difficulty', preview.settings.difficulty],
            ['Focus', preview.settings.focus],
            ['Questions', preview.settings.max_questions],
          ]} />
          <button className="primary" onClick={start} disabled={action.pending}>{action.pending ? 'Preparing your interview…' : 'Start interview'}</button>
        </section>
      )}
    </>
  )
}

function AnswerForm({ onSubmit, pending }) {
  const [answer, setAnswer] = useState('')

  return (
    <form className="card" onSubmit={(event) => { event.preventDefault(); onSubmit(answer.trim()) }}>
      <label>
        Your answer
        <textarea rows="9" value={answer} onChange={(event) => setAnswer(event.target.value)} disabled={pending} maxLength={12000} required placeholder="Explain your reasoning and any relevant trade-offs…" />
      </label>
      <button className="primary" disabled={pending || !answer.trim()}>{pending ? 'Evaluating your answer…' : 'Submit answer'}</button>
    </form>
  )
}

function Evaluation({ result }) {
  return (
    <section>
      <h2>Your answer evaluation</h2>
      <p className="muted">Feedback for question {result.evaluated_turn_number}</p>
      <Metrics items={[
        ['Overall score', `${result.score}/5`],
        ['Questions answered', `${result.questions_answered}/${result.max_questions}`],
      ]} />
      <Rubric scores={result.rubric} />
      <div className="card">
        <h2>Interviewer feedback</h2>
        <p className="prose">{result.feedback}</p>
        <div className="columns">
          <div><h3>What you did well</h3><TextList items={result.strengths} empty="No specific strengths were returned." /></div>
          <div><h3>Areas to improve</h3><TextList items={result.gaps} empty="No specific gaps were returned." /></div>
        </div>
        <Details label="View technical response details" data={result} />
      </div>
    </section>
  )
}

export function Interview({ request, sessionId, navigate }) {
  const [current, setCurrent] = useState()
  const [evaluation, setEvaluation] = useState()
  const action = useAction()
  const path = `/interviews/${sessionId}`
  const load = useCallback((signal) => sessionId ? request(path, { signal }) : Promise.resolve(null), [request, path, sessionId])
  const { data, error, reload } = useLoad(load)
  const session = current || data

  useEffect(() => {
    if (session?.status === 'completed') navigate(`/report?session=${sessionId}`, true)
  }, [navigate, session, sessionId])

  function submit(answer) {
    action.run(async (signal) => {
      const result = await request(`${path}/answers`, { method: 'POST', json: answer ? { answer } : {}, signal })
      setEvaluation(result)
      setCurrent({
        ...session,
        status: result.session_status,
        questions_answered: result.questions_answered,
        current_question: result.next_question,
      })
    }, async (signal) => {
      // An evaluated answer can be saved before next-question generation fails.
      try {
        setCurrent(await request(path, { signal }))
      } catch {
        // The submission error stays visible and the user can check again.
      }
    })
  }

  if (!sessionId) return (
    <>
      <Notice>Start an interview or choose an unfinished session from your history.</Notice>
      <div className="actions">
        <RouteLink className="button primary" to="/new_interview">New interview</RouteLink>
        <RouteLink className="button" to="/history">Open interview history</RouteLink>
      </div>
    </>
  )
  if (!session) return <LoadStatus error={error} retry={reload} message="Loading your interview…" />
  if (session.status === 'completed') return <Notice>Opening your study report…</Notice>

  const question = session.current_question
  const evidence = question?.evidence
  return (
    <>
      <p className="lede">{session.repository_url} <span className="capitalize">· {session.difficulty} · {session.focus}</span></p>
      <label className="score progress">
        <span>Interview progress <strong>{session.questions_answered}/{session.max_questions}</strong></span>
        <progress max={session.max_questions} value={session.questions_answered} />
      </label>
      {action.error && (
        <Notice error>{action.error.message}</Notice>
      )}
      {question ? (
        <>
          <section className="card">
            <p className="muted">Question {question.turn_number} of {session.max_questions}</p>
            <h2>{question.question}</h2>
            {question.focus_area === 'Project experience' ? <p className="muted">Answer from your own experience on this project.</p> : evidence?.excerpt?.trim() ? (
              <details open>
                <summary>Source code for this question</summary>
                <p className="muted">{evidence.path}{evidence.start_line && evidence.end_line ? ` · lines ${evidence.start_line}–${evidence.end_line}` : ''}</p>
                <pre><code>{evidence.excerpt}</code></pre>
              </details>
            ) : <p className="muted">No source excerpt is available for this question.</p>}
          </section>
          <AnswerForm key={question.turn_id} onSubmit={submit} pending={action.pending} />
          {action.error && <button disabled={action.pending} onClick={() => { setCurrent(undefined); reload() }}>Reload interview state</button>}
        </>
      ) : session.questions_answered ? (
        <div className="card">
          <p>Your answer is saved. Continue to generate the next question.</p>
          <button className="primary" disabled={action.pending} onClick={() => submit()}>{action.pending ? 'Generating the next question…' : 'Retry next question'}</button>
        </div>
      ) : (
        <div className="card">
          <Notice error>No current question was returned.</Notice>
          <Details label="Inspect session response" data={session} />
        </div>
      )}
      {evaluation && <Evaluation result={evaluation} />}
      <div className="actions">
        <RouteLink className="button" to="/history">Back to interview history</RouteLink>
        <RouteLink className="button" to={`/report?session=${sessionId}`}>Open study report</RouteLink>
      </div>
    </>
  )
}
