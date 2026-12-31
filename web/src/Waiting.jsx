import { useEffect, useState } from 'react'
import Answer from './Answer.jsx'
import { from, minutes, minutesSince } from './words.js'

const FIRST = 5 // shown before "Show more"
const SLOW = 10 // minutes after which reading a message takes too long (a guess)

const WHY = {
  check_transcript: 'Nobody has listened to this voice note yet.',
  no_transcript: 'Nobody has listened to this voice note yet, and the computer could not write a draft.',
  bad_reply: "The AI's answer failed the checks, so it was not used.",
  declined: 'The AI gave no answer for this message.',
  service_unavailable: 'The AI could not be reached.',
  no_facts: 'The AI found no facts in this message.',
}

function Recording({ id, onPlayed, onProblem }) {
  const [sound, setSound] = useState(null)
  const [problem, setProblem] = useState('')
  useEffect(() => () => sound && URL.revokeObjectURL(sound), [sound])

  // The whole file is fetched first, so the player can jump back to any word.
  const load = async () => {
    setProblem('')
    try {
      const answer = await fetch(`/api/messages/${id}/recording`)
      if (!answer.ok) {
        const { detail } = await answer.json().catch(() => ({}))
        throw new Error(typeof detail === 'string' ? detail : '')
      }
      setSound(URL.createObjectURL(await answer.blob()))
    } catch (error) {
      onProblem()
      setProblem(`The recording could not be opened. ${error.message}`)
    }
  }
  return (
    <>
      {sound ? (
        <audio
          controls
          autoPlay
          src={sound}
          aria-label="Voice note"
          onEnded={onPlayed}
          onError={() => {
            onProblem()
            setProblem('This browser cannot play the recording.')
          }}
        />
      ) : (
        <button onClick={load}>Play voice note</button>
      )}
      {problem && (
        <p role="alert" className="warn">
          {problem}
        </p>
      )}
    </>
  )
}

function Message({ item, now, busy, decide }) {
  const [played, setPlayed] = useState(false)
  const [unplayable, setUnplayable] = useState(false)
  return (
    <li className="item">
      <article aria-label={`Waiting message ${item.message_id}`}>
        <p>
          <span className="tag p4">Urgency not known</span>{' '}
          <strong>Waiting {minutes(minutesSince(item.received_at, now))}</strong>{' '}
          <span className="soft">{from(item)}</span>
        </p>
        {item.text != null && <blockquote>{item.text}</blockquote>}
        {item.recording && (
          <Recording
            id={item.id}
            onPlayed={() => setPlayed(true)}
            onProblem={() => setUnplayable(true)}
          />
        )}
        {item.draft_transcript && (
          <>
            <p className="soft">The computer&apos;s draft, which may be wrong:</p>
            <blockquote>{item.draft_transcript}</blockquote>
          </>
        )}
        <p className="soft">{WHY[item.reason] || 'A person must look at this message.'}</p>
        <Answer {...{ item, played, unplayable, busy, decide }} />
      </article>
    </li>
  )
}

function Messages({ items, count, ...shared }) {
  const [all, setAll] = useState(false)
  const shown = all ? items : items.slice(0, FIRST)
  return (
    <>
      <ul>
        {shown.map((item) => (
          <Message key={item.review_id} item={item} {...shared} />
        ))}
      </ul>
      {items.length > shown.length && (
        <button onClick={() => setAll(true)}>Show {items.length - shown.length} more</button>
      )}
      {all && count > items.length && (
        <p className="soft">{count - items.length} more will show when these are answered.</p>
      )}
    </>
  )
}

export default function Waiting({ state, busy, decide }) {
  const { waiting, now } = state
  if (!waiting) return null
  const { count, items, no_facts_count: noFactsCount, no_facts: noFacts } = waiting
  const { count: reading, oldest_since: oldest } = waiting.still_reading
  const shared = { now, busy, decide }
  const longest = reading ? minutesSince(oldest, now) : 0
  return (
    <section className={`band ${count ? 'waiting' : ''}`} aria-labelledby="waiting-title">
      <h2 id="waiting-title">Messages waiting for a person: {count}</h2>
      {count > 0 ? (
        <>
          <p>
            These are not in the incidents or the boat plan yet, and any of them could be urgent. The
            longest wait is first.
          </p>
          <Messages items={items} count={count} {...shared} />
        </>
      ) : (
        <p className="soft">Every message the computer could not read has been checked.</p>
      )}
      {reading > 0 && (
        <p className={longest >= SLOW ? 'warn' : 'soft'}>
          The computer is still working on {reading} {reading === 1 ? 'message' : 'messages'}. The
          longest has taken {minutes(longest)}.
          {longest >= SLOW && ' That is too long. Check that all the programs are running.'}
        </p>
      )}
      {noFactsCount > 0 && (
        <details>
          <summary>The AI found no facts in these ({noFactsCount})</summary>
          <p className="soft">Many are harmless, such as a thank you. Look for any it misread.</p>
          <Messages items={noFacts} count={noFactsCount} {...shared} />
        </details>
      )}
    </section>
  )
}
