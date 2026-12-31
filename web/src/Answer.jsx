import { useState } from 'react'
import { NEEDS } from './words.js'

const YES_NO = [
  ['has_children', 'A child aged 12 or under?'],
  ['has_elderly', 'Someone aged 60 or over?'],
  ['has_limited_mobility', 'Someone who cannot move without help?'],
]
const DANGER = [
  ['3', 'Life at risk now, such as on a roof or in the water'],
  ['2', 'Trapped, or cannot leave safely'],
  ['1', 'Safe for now, but needs help'],
  ['0', 'Safe, and needs nothing'],
]
const EMPTY = {
  people_min: '',
  people_max: '',
  has_children: '',
  has_elderly: '',
  has_limited_mobility: '',
  place: '',
  needs: [],
  danger: '',
}

// Anything left blank is sent as null, which means the message did not say.
const number = (value) => (value === '' ? null : Number(value))
const report = (group) => ({
  people_min: number(group.people_min),
  people_max: number(group.people_max),
  ...Object.fromEntries(YES_NO.map(([k]) => [k, group[k] === '' ? null : group[k] === 'yes'])),
  place_words: group.place
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean),
  needs: group.needs,
  danger: number(group.danger),
})
const isBlank = (group) =>
  Object.values(group).every((value) => (typeof value === 'string' ? !value.trim() : !value.length))

function Group({ group, change, title }) {
  const set = (name) => (event) => change({ ...group, [name]: event.target.value })
  const count = (name, label) => (
    <label>
      {label}
      <input type="number" min="0" max="1000000" step="1" value={group[name]} onChange={set(name)} />
    </label>
  )
  const choice = (name, label, options) => (
    <label key={name}>
      {label}
      <select value={group[name]} onChange={set(name)}>
        <option value="">Not stated</option>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  )
  const tick = (need) => () =>
    change({
      ...group,
      needs: group.needs.includes(need)
        ? group.needs.filter((n) => n !== need)
        : [...group.needs, need],
    })
  return (
    <fieldset>
      <legend>{title}</legend>
      {choice('danger', 'How dangerous is it?', DANGER)}
      <label>
        Where are they? Copy the exact words from the message, one place on each line.
        <textarea rows="2" value={group.place} onChange={set('place')} />
      </label>
      <div className="fields">
        {count('people_min', 'People, at least')}
        {count('people_max', 'People, at most')}
      </div>
      <div className="fields">
        {YES_NO.map(([name, label]) =>
          choice(name, label, [
            ['yes', 'Yes'],
            ['no', 'No'],
          ]),
        )}
      </div>
      <div className="row" role="group" aria-label="What do they need?">
        <span>Needs:</span>
        {Object.entries(NEEDS).map(([need, label]) => (
          <label key={need} className="tick">
            <input type="checkbox" checked={group.needs.includes(need)} onChange={tick(need)} />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

function Facts({ busy, send }) {
  const [groups, setGroups] = useState([EMPTY])
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send({ outcome: 'filled_in', reports: groups.map(report) })
      }}
    >
      <p>Fill in only what the message says. Anything left blank stays &quot;not known&quot;.</p>
      {groups.map((group, place) => (
        <Group
          key={place}
          group={group}
          title={groups.length > 1 ? `Group ${place + 1}` : 'The people in this message'}
          change={(changed) => setGroups(groups.map((g, i) => (i === place ? changed : g)))}
        />
      ))}
      <div className="row">
        <button className="go" disabled={busy || groups.some(isBlank)}>
          Save these facts
        </button>
        <button type="button" onClick={() => setGroups([...groups, EMPTY])}>
          Add a group in another place
        </button>
        {groups.length > 1 && (
          <button type="button" className="plain" onClick={() => setGroups(groups.slice(0, -1))}>
            Remove the last group
          </button>
        )}
      </div>
    </form>
  )
}

function Words({ draft, played, busy, send }) {
  const [text, setText] = useState(draft || '')
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send({ outcome: 'heard', text: text.trim() })
      }}
    >
      <label>
        What do you hear? Correct the draft, or write it all.
        <textarea
          rows="4"
          maxLength={4000}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <p className="soft">
        {played
          ? 'The saved words cannot be changed later, so check them first.'
          : 'Play the voice note to the end before you save.'}
      </p>
      <button className="go" disabled={busy || !played || !text.trim()}>
        Save these words
      </button>
    </form>
  )
}

function Nothing({ busy, send }) {
  const [note, setNote] = useState('')
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send({ outcome: 'nothing_to_extract', note: note.trim() })
      }}
    >
      <label>
        Why is there nothing to report?
        <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
      </label>
      <button className="go" disabled={busy || !note.trim()}>
        Nobody needs help in this message
      </button>
    </form>
  )
}

// played: the voice note was heard to the end. unplayable: it could not be opened.
export default function Answer({ item, played, unplayable, busy, decide }) {
  const [open, setOpen] = useState(null)
  const send = (answer) => decide(`review/${item.review_id}`, answer, 'resolved_by')
  const isVoice = item.text == null
  const option = (name, label, disabled) => (
    <button aria-expanded={open === name} disabled={disabled} onClick={() => setOpen(name)}>
      {label}
    </button>
  )
  return (
    <>
      <div className="row">
        {isVoice ? option('words', 'Write what you hear') : option('facts', 'Fill in the facts')}
        {option('nothing', 'Nothing to report', isVoice && !played && !unplayable)}
        {item.reason !== 'no_facts' && (
          <button disabled={busy} onClick={() => send({ outcome: 'try_again' })}>
            Let the computer try again
          </button>
        )}
      </div>
      {open === 'words' && isVoice && (
        <Words draft={item.draft_transcript} played={played} busy={busy} send={send} />
      )}
      {open === 'facts' && <Facts busy={busy} send={send} />}
      {open === 'nothing' && <Nothing busy={busy} send={send} />}
    </>
  )
}
