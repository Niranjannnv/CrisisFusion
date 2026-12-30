import { useState } from 'react'
import { minutes, people, place } from './words.js'

const REASONS = [
  ['not_this_boat', 'Not this boat for this incident'],
  ['boat_unavailable', 'The boat is not available'],
  ['check_first', 'Check with the caller first'],
]

export function Tag({ incident }) {
  if (incident.verdict === 'false') return <span className="tag p4">False report</span>
  if (incident.state === 'closed') return <span className="tag p4">Closed</span>
  if (incident.priority == null) return <span className="tag p4">Priority not known</span>
  return <span className={`tag p${incident.priority}`}>Priority {incident.priority}</span>
}

export default function PlanPanel({ state, busy, decide, pick }) {
  const [rejecting, setRejecting] = useState(null)
  const { plan, dispatches, boats, incidents } = state
  const find = (id) => incidents.find((i) => i.incident_id === id)

  const title = (id) => (
    <button className="plain" onClick={() => pick(id)}>
      {id}: {place(find(id))}
    </button>
  )
  const choose = async (path, suggestion, extra) => {
    const { boat_id, incident_id } = suggestion
    await decide(path, { boat_id, incident_id, plan_version: plan.version, ...extra })
    setRejecting(null)
  }
  const list = (heading, rows) =>
    rows.length > 0 && (
      <>
        <h3>{heading}</h3>
        <ul>
          {rows.map((row) => (
            <li key={row.incident_id} className="item">
              <Tag incident={find(row.incident_id)} /> {title(row.incident_id)}
              <p className="soft">{row.reason}</p>
            </li>
          ))}
        </ul>
      </>
    )

  return (
    <section aria-labelledby="plan-title">
      <h2 id="plan-title">Boat plan</h2>

      {dispatches.length > 0 && <h3>Approved by a person</h3>}
      {dispatches.map((d) => (
        <article key={d.number} className="item done" aria-label={`Approved ${d.boat_id}`}>
          <strong>{d.boat_id}</strong> to {title(d.incident_id)}
          <p className="soft">Approved by {d.by}. Nothing was really sent.</p>
          {d.warning && <p className="warn">Check this: {d.warning}</p>}
          <button disabled={busy} onClick={() => decide('undo', { number: d.number })}>
            Take back approval
          </button>
        </article>
      ))}

      <h3>Suggested, waiting for you</h3>
      {plan.suggestions.length === 0 && <p>No boat is suggested right now.</p>}
      {plan.suggestions.map((s) => {
        const incident = find(s.incident_id)
        const key = `${s.boat_id} ${s.incident_id}`
        return (
          <article key={key} className="item" aria-label={`Suggested ${s.boat_id}`}>
            <div className="row">
              <Tag incident={incident} />
              <strong>{s.boat_id}</strong>
            </div>
            {title(s.incident_id)}
            <p>
              {s.seats} seats, {people(incident)}. About {minutes(s.minutes)}, {s.km} km.
            </p>
            <p className="soft">
              {incident.priority_reason} From {incident.priority_message_ids.join(', ')}.
            </p>
            {s.notes.map((note) => (
              <p key={note} className="warn">
                {note}
              </p>
            ))}
            {rejecting === key ? (
              <div className="row" role="group" aria-label="Why reject it?">
                <strong>Why?</strong>
                {REASONS.map(([why, label]) => (
                  <button key={why} disabled={busy} onClick={() => choose('reject', s, { why })}>
                    {label}
                  </button>
                ))}
                <button className="plain" onClick={() => setRejecting(null)}>
                  Cancel
                </button>
              </div>
            ) : (
              <div className="row">
                <button className="go" disabled={busy} onClick={() => choose('approve', s)}>
                  Approve
                </button>
                <button disabled={busy} onClick={() => setRejecting(key)}>
                  Reject
                </button>
              </div>
            )}
          </article>
        )
      })}

      {list('Waiting, no boat can come', plan.waiting)}
      {list('A person must check these first', plan.needs_person)}
      {list('No rescue boat needed now', plan.not_needed)}

      <h3>Boats</h3>
      <ul>
        {boats.map((boat) => (
          <li key={boat.boat_id}>
            {boat.boat_id}: {boat.seats} seats, at {boat.at}
            {!boat.available && ', not available'}
          </li>
        ))}
      </ul>
    </section>
  )
}
