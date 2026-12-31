import { useEffect, useRef, useState } from 'react'

const SPEEDS = [
  [1, 'as it happened'],
  [5, '5 times faster'],
  [30, '30 times faster'],
]

// Plays a prepared day: one message at a time, or by itself with the real gaps.
export default function Playback({ replay, busy, load, unpick, setProblem }) {
  const { number, count, seconds_to_next: gap, practice, can_practise: canPractise } = replay
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [sure, setSure] = useState(false)
  const since = useRef(0) // when the wait for the next message began
  const finished = number === count

  useEffect(() => {
    since.current = Date.now()
  }, [playing, number])

  // A decision made meanwhile must not start the wait again, so it counts from "since".
  useEffect(() => {
    if (!playing || busy || finished) return undefined
    const left = since.current + (gap * 1000) / speed - Date.now()
    const timer = setTimeout(async () => {
      if (!(await load('next-message', {}))) setPlaying(false)
    }, Math.max(left, 0))
    return () => clearTimeout(timer)
  }, [playing, busy, finished, number, gap, speed, load])

  async function open(event) {
    const [file] = event.target.files
    event.target.value = '' // so the same file can be chosen again
    if (!file) return
    let messages
    try {
      messages = JSON.parse(await file.text())
    } catch {
      setProblem('This is not a practice file.')
      return
    }
    setPlaying(false)
    unpick()
    load('practice', messages)
  }

  return (
    <>
      <span>
        {practice && <strong>{practice}: </strong>}
        Message {number} of {count}
      </span>
      <button
        className="go"
        disabled={busy || finished}
        onClick={() => {
          unpick()
          load('next-message', {})
        }}
      >
        Next message
      </button>
      <button disabled={finished} onClick={() => setPlaying(!playing)}>
        {playing && !finished ? 'Pause' : 'Let them arrive'}
      </button>
      <label>
        Speed{' '}
        <select value={speed} onChange={(event) => setSpeed(Number(event.target.value))}>
          {SPEEDS.map(([times, words]) => (
            <option key={times} value={times}>
              {words}
            </option>
          ))}
        </select>
      </label>
      <button
        disabled={busy}
        title="Forgets every decision about this invented day"
        onClick={() => {
          if (practice && !sure) {
            setSure(true)
            return
          }
          setSure(false)
          setPlaying(false)
          unpick()
          load('start-over', {})
        }}
      >
        {sure ? 'Really delete my decisions?' : 'Start over'}
      </button>
      {sure && <button onClick={() => setSure(false)}>Keep them</button>}
      {canPractise && (
        <details>
          <summary>Practice flood</summary>
          <label className="file">
            Open a practice file
            <input type="file" accept=".json,application/json" disabled={busy} onChange={open} />
          </label>
          <a href="/api/results" download="practice-results.json">
            Save what happened as a file
          </a>
        </details>
      )}
    </>
  )
}
