import { useState } from 'react'
import { Tag } from './PlanPanel.jsx'
import { ROLES, because, from, needs, people, place, yesNo } from './words.js'

const PRECISION = { spot: 'Exact place', area: 'Only the village is known', unknown: null }
const VERDICT = {
  supported: 'Supported by the messages',
  unverifiable: 'Nobody at the place has confirmed it',
  false: 'False report',
}

function Fact({ label, children }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children ?? <span className="soft">Not stated</span>}</dd>
    </>
  )
}

function UndoMerge({ message, incident, busy, decide }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  if (!open) {
    return <button onClick={() => setOpen(true)}>Undo merge of {message.message_id}</button>
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        decide('undo-merge', {
          incident_id: incident.incident_id,
          message_id: message.message_id,
          reason: reason.trim(),
        })
      }}
    >
      <label>
        Why does {message.message_id} not belong here?
        <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
      </label>
      <div className="row">
        <button className="go" disabled={busy || !reason.trim()}>
          Make it a separate incident
        </button>
        <button type="button" className="plain" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

export default function IncidentDetail({ state, incident, busy, decide }) {
  const undone = state.log.filter((d) => d.kind === 'undo_merge' && d.undone_by == null)
  return (
    <section aria-labelledby="detail-title">
      <h2 id="detail-title">
        {incident.incident_id}: {place(incident)}
      </h2>
      <p>
        <Tag incident={incident} /> {because(incident)}
      </p>
      <dl>
        <Fact label="People">{people(incident)}</Fact>
        <Fact label="Needs">{needs(incident)}</Fact>
        <Fact label="Children">{yesNo(incident.has_children)}</Fact>
        <Fact label="Older people">{yesNo(incident.has_elderly)}</Fact>
        <Fact label="Cannot move alone">{yesNo(incident.has_limited_mobility)}</Fact>
        <Fact label="Place">{PRECISION[incident.place_precision]}</Fact>
        <Fact label="Checked">{VERDICT[incident.verdict]}</Fact>
      </dl>

      {incident.conflicts.length > 0 && (
        <>
          <h3>Where the messages disagree</h3>
          <ul>
            {incident.conflicts.map((conflict, index) => (
              <li key={index} className="item">
                {conflict.statements.map((s) => `${s.message_id} says ${s.says}`).join('; ')}.
                <p className="soft">{conflict.settled || 'Not settled, so it is left open.'}</p>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3>The messages behind it</h3>
      <p className="soft">Original words are never changed.</p>
      {incident.messages.map((message) => {
        const id = message.message_id
        const split = undone.find(
          (d) => d.message_id === id && d.other_incident_id === incident.incident_id,
        )
        return (
          <article key={id} className="item" aria-label={`Message ${id}`}>
            <p className="soft">{from(message)}</p>
            <blockquote lang={message.language || undefined}>{message.text}</blockquote>
            {message.english && <p className="soft">In English: {message.english}</p>}
            <p>
              <strong>{ROLES[message.role]}.</strong> {message.reason}
            </p>
            {split && (
              <>
                <p>
                  {split.by} separated it from {split.incident_id}: {split.reason}
                </p>
                <button disabled={busy} onClick={() => decide('undo', { number: split.number })}>
                  Put it back in {split.incident_id}
                </button>
              </>
            )}
            {message.can_undo_merge && (
              <UndoMerge {...{ message, incident, busy, decide }} />
            )}
          </article>
        )
      })}
    </section>
  )
}
