import { useState } from 'react'

function Question({ question, busy, decide, pick }) {
  const [reason, setReason] = useState('')
  const answer = (same) =>
    decide('answer', { question_id: question.question_id, same, reason: reason.trim() })
  const side = (incident, message, text) => (
    <li>
      <button className="plain" onClick={() => pick(incident)}>
        {incident}
      </button>{' '}
      <span className="soft">{message}</span>
      <blockquote>{text}</blockquote>
    </li>
  )
  return (
    <article className="item" aria-label={`Question ${question.question_id}`}>
      <ul>
        {side(question.other_incident_id, question.other_message_id, question.other_text)}
        {side(question.incident_id, question.message_id, question.text)}
      </ul>
      <p className="soft">Why it is unclear: {question.reason}.</p>
      <label className="stack">
        How do you know?
        <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
      </label>
      <div className="row">
        <button disabled={busy || !reason.trim()} onClick={() => answer(true)}>
          Same people, merge them
        </button>
        <button disabled={busy || !reason.trim()} onClick={() => answer(false)}>
          Different people
        </button>
      </div>
    </article>
  )
}

export default function Questions({ state, busy, decide, pick }) {
  if (!state.questions.length) return null
  return (
    <details className="questions">
      <summary>Could these be the same people? ({state.questions.length})</summary>
      {state.questions.map((question) => (
        <Question key={question.question_id} {...{ question, busy, decide, pick }} />
      ))}
    </details>
  )
}
