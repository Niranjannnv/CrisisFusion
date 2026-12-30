import { useState } from 'react'
import { clock } from './words.js'

export function RouteList({ state, busy, decide }) {
  const [link, setLink] = useState('')
  const [reason, setReason] = useState('')
  const open = state.links.filter((l) => !l.blocked)
  const blocks = state.log.filter((d) => d.kind === 'block_route' && d.undone_by == null)
  const label = (l) => l.ends.join(' to ')

  return (
    <details className="routes" open={blocks.length > 0}>
      <summary>Blocked water routes ({blocks.length})</summary>
      <ul>
        {blocks.map((d) => (
          <li key={d.number} className="row">
            <span>
              {label(state.links.find((l) => l.link_id === d.link_id))}: {d.reason}
            </span>
            <button disabled={busy} onClick={() => decide('undo', { number: d.number })}>
              Open it again
            </button>
          </li>
        ))}
      </ul>
      <form
        onSubmit={async (event) => {
          event.preventDefault()
          if (await decide('block-route', { link_id: link, reason: reason.trim() })) {
            setLink('')
            setReason('')
          }
        }}
      >
        <label>
          Route
          <select value={link} onChange={(e) => setLink(e.target.value)}>
            <option value="">Choose a route</option>
            {open.map((l) => (
              <option key={l.link_id} value={l.link_id}>
                {label(l)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Why is it blocked?
          <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        </label>
        <button disabled={busy || !link || !reason.trim()}>Mark as blocked</button>
      </form>
    </details>
  )
}

export function DecisionLog({ state, busy, decide }) {
  return (
    <section className="band" aria-labelledby="log-title">
      <h2 id="log-title">Decisions so far</h2>
      <p className="soft">
        {state.saved
          ? 'Every decision is saved in the database, and undoing one adds a line.'
          : 'This sample day is not saved, so the list is forgotten when the program closes.'}
      </p>
      {state.log.length === 0 && <p>None yet.</p>}
      <ol className="log">
        {[...state.log].reverse().map((d) => (
          <li key={d.number} className="item">
            {d.undone_by == null ? d.text : <s>{d.text}</s>}
            {d.reason && ` Reason: ${d.reason}`}
            <span className="soft">
              {' '}
              {d.by}, {clock(d.at)}
              {d.undone_by != null && ', undone'}
            </span>{' '}
            {!['undo', 'keep_apart'].includes(d.kind) && d.undone_by == null && (
              <button
                disabled={busy}
                aria-label={`Undo: ${d.text}`}
                onClick={() => decide('undo', { number: d.number })}
              >
                Undo
              </button>
            )}
          </li>
        ))}
      </ol>
    </section>
  )
}
