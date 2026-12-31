import { useCallback, useEffect, useRef, useState } from 'react'
import { DecisionLog, RouteList } from './Decisions.jsx'
import IncidentDetail from './IncidentDetail.jsx'
import IncidentList from './IncidentList.jsx'
import MapView from './MapView.jsx'
import PlanPanel from './PlanPanel.jsx'
import Questions from './Questions.jsx'
import Waiting from './Waiting.jsx'
import { clock } from './words.js'

async function call(path, body) {
  const options = body && {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  }
  let answer
  try {
    answer = await fetch(`/api/${path}`, options)
  } catch {
    throw new Error('The dashboard program is not answering. Is the window that started it still open?')
  }
  const data = await answer.json().catch(() => ({}))
  if (!answer.ok) {
    const { detail } = data
    throw new Error(typeof detail === 'string' ? detail : 'That was not accepted.')
  }
  return data
}

export default function App() {
  const [state, setState] = useState(null)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [picked, setPicked] = useState(null)
  const nameBox = useRef(null)

  const load = useCallback(async (path, body) => {
    setBusy(true)
    try {
      setState(await call(path, body))
      setProblem('')
      return true
    } catch (error) {
      setProblem(error.message)
      // The plan may have moved on, so show the current one next to the problem.
      if (body) await call('state').then(setState, () => {})
      return false
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    load('state')
  }, [load])

  // Real messages arrive by themselves, so look again every few seconds.
  const live = state != null && !state.replay
  useEffect(() => {
    if (!live) return undefined
    let lost = null
    const timer = setInterval(async () => {
      try {
        setState(await call('state'))
        // Clear only our own message, not a refusal the person may still be reading.
        const old = lost
        if (old) setProblem((now) => (now === old ? '' : now))
        lost = null
      } catch (error) {
        lost = error.message
        setProblem(lost)
      }
    }, 5000)
    return () => clearInterval(timer)
  }, [live])

  // Every decision carries the name of the person making it.
  const decide = (path, body, nameField = 'by') => {
    if (!name.trim()) {
      setProblem('Type your name first. A person must make every decision.')
      nameBox.current?.focus()
      return Promise.resolve(false)
    }
    return load(path, { ...body, [nameField]: name.trim() })
  }

  if (!state) return <p className="band">{problem || 'Loading…'}</p>

  const { replay, newest_message: message } = state
  const newest = state.incidents.find((incident) =>
    incident.messages.some((m) => m.message_id === message?.message_id),
  )
  const selected =
    state.incidents.find((i) => i.incident_id === picked) || newest || state.incidents[0]
  const shared = { state, busy, decide, pick: setPicked }

  return (
    <>
      <header className="band">
        <h1>CrisisFusion</h1>
        <p>A suggested boat plan from flood messages. A person must approve every boat.</p>
      </header>
      <p className="band notice">
        <strong>Not a live rescue tool.</strong> The messages, boats and water routes are invented,
        and approving a boat sends nothing.
      </p>

      <section className="band time" aria-label="Messages">
        <div className="row">
          <strong className="clock">{clock(state.now)}</strong>
          {replay ? (
            <>
              <span>
                Message {replay.number} of {replay.count}
              </span>
              <button
                className="go"
                disabled={busy || replay.number === replay.count}
                onClick={() => {
                  setPicked(null)
                  load('next-message', {})
                }}
              >
                Next message
              </button>
              <button
                disabled={busy}
                title="Forgets every decision about this invented day"
                onClick={() => {
                  setPicked(null)
                  load('start-over', {})
                }}
              >
                Start over
              </button>
            </>
          ) : (
            <span>Looks for new messages every 5 seconds</span>
          )}
          <label className="name">
            Your name
            <input
              ref={nameBox}
              value={name}
              maxLength={80}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
        </div>
        <div className="columns">
          <div>
            <h2>Newest message</h2>
            {message?.text && <blockquote>{message.text}</blockquote>}
            {message && !message.text && <p>A voice note, {message.message_id}. Listen to it below.</p>}
            {!message && <p>No messages yet.</p>}
            {message && !newest && <p className="soft">It is not part of any incident.</p>}
            {message?.english && <p className="soft">In English: {message.english}</p>}
          </div>
          <div aria-live="polite">
            <h2>What just changed in the plan</h2>
            <p className="soft">{state.last_change.cause}</p>
            {state.last_change.lines.length ? (
              <ul>
                {state.last_change.lines.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            ) : (
              <p>No suggested boat changed.</p>
            )}
          </div>
        </div>
      </section>

      <p role="alert" className={problem ? 'band problem' : 'hidden'}>
        {problem}
      </p>

      <Waiting {...shared} />

      <main className="band columns">
        <div>
          <MapView {...shared} selected={selected?.incident_id} />
          <RouteList {...shared} />
        </div>
        <div>
          <Questions {...shared} />
          <PlanPanel {...shared} />
        </div>
      </main>
      <div className="band columns">
        <IncidentList {...shared} selected={selected?.incident_id} />
        {selected && (
          <IncidentDetail key={selected.incident_id} {...shared} incident={selected} />
        )}
      </div>
      <DecisionLog {...shared} />
    </>
  )
}
