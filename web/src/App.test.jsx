import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from './App.jsx'

// The map needs a real browser, so these tests leave it out.
vi.mock('./MapView.jsx', () => ({ default: () => null }))

const message = {
  message_id: 'D-09',
  text: 'Yellow house, 5 of us <b>now</b>',
  received_at: '2026-07-20T08:35:00+05:30',
  role: 'update',
  reason: 'Same bridge.',
  can_undo_merge: true,
}
const state = {
  now: '2026-07-20T08:35:00+05:30',
  replay: { number: 9, count: 12 },
  newest_message: message,
  saved: true,
  questions: [],
  waiting: null,
  incidents: [
    {
      incident_id: 'DAY-1',
      place_name: null,
      place_precision: 'spot',
      people_min: null,
      people_max: null,
      has_children: null,
      needs: [],
      conflicts: [],
      verdict: 'supported',
      state: 'open',
      priority: 2,
      priority_reason: 'Trapped.',
      priority_message_ids: ['D-09'],
      first_message_at: '2026-07-20T06:10:00+05:30',
      messages: [message],
    },
  ],
  boats: [{ boat_id: 'Boat 2', seats: 10, at: 'Nedumudy', available: true }],
  links: [],
  points: {},
  plan: {
    version: 'v1',
    suggestions: [
      { boat_id: 'Boat 2', incident_id: 'DAY-1', seats: 10, minutes: 5, km: 1, points: [], notes: [] },
    ],
    waiting: [],
    needs_person: [],
    not_needed: [],
  },
  dispatches: [],
  log: [],
  last_change: { cause: 'D-09 arrived.', lines: [] },
}

let sent
beforeEach(() => {
  sent = []
  global.fetch = vi.fn(async (path, options) => {
    if (options) sent.push([path, JSON.parse(options.body)])
    return { ok: true, json: async () => state }
  })
})
afterEach(cleanup)

test('approving without a name sends nothing', async () => {
  render(<App />)
  await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))
  expect(sent).toEqual([])
  expect(screen.getByRole('alert').textContent).toMatch(/name first/)
})

test('approving sends the name and the plan the person saw', async () => {
  render(<App />)
  await userEvent.type(await screen.findByLabelText('Your name'), 'Asha')
  await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(sent).toEqual([
    ['/api/approve', { boat_id: 'Boat 2', incident_id: 'DAY-1', plan_version: 'v1', by: 'Asha' }],
  ])
})

test('undoing a merge needs a reason', async () => {
  render(<App />)
  await userEvent.type(await screen.findByLabelText('Your name'), 'Asha')
  await userEvent.click(screen.getByRole('button', { name: 'Undo merge of D-09' }))
  const confirm = screen.getByRole('button', { name: 'Make it a separate incident' })
  expect(confirm.disabled).toBe(true)
  await userEvent.type(screen.getByLabelText(/not belong/), 'Another house')
  await userEvent.click(confirm)
  expect(sent[0][1]).toEqual({
    incident_id: 'DAY-1',
    message_id: 'D-09',
    reason: 'Another house',
    by: 'Asha',
  })
})

test('unknown facts say so, and message text is shown as plain text', async () => {
  render(<App />)
  const detail = within(await screen.findByRole('region', { name: /DAY-1/ }))
  expect(detail.getByText('number of people not known')).toBeTruthy()
  expect(detail.getAllByText('Not stated').length).toBeGreaterThan(3)
  expect(detail.getByText('Yellow house, 5 of us <b>now</b>')).toBeTruthy()
})

test('an empty day can be shown', async () => {
  const empty = { ...state, incidents: [], newest_message: null, plan: { ...state.plan, suggestions: [] } }
  global.fetch = vi.fn(async () => ({ ok: true, json: async () => empty }))
  render(<App />)
  expect(await screen.findByText('No messages yet.')).toBeTruthy()
})

test('saying two messages are about the same people needs a reason', async () => {
  const question = {
    question_id: 4,
    reason: 'Same landmark',
    incident_id: 'I-3',
    other_incident_id: 'I-1',
    message_id: 'D-03',
    text: 'one',
    other_message_id: 'D-01',
    other_text: 'two',
  }
  const asked = { ...state, questions: [question] }
  global.fetch = vi.fn(async (path, options) => {
    if (options) sent.push([path, JSON.parse(options.body)])
    return { ok: true, json: async () => asked }
  })
  render(<App />)
  await userEvent.type(await screen.findByLabelText('Your name'), 'Asha')
  const same = screen.getByText('Same people, merge them')
  expect(same.disabled).toBe(true)
  await userEvent.type(screen.getByLabelText('How do you know?'), 'Phoned them')
  await userEvent.click(same)
  expect(sent).toEqual([
    ['/api/answer', { question_id: 4, same: true, reason: 'Phoned them', by: 'Asha' }],
  ])
})

const waitingItem = (number, changes) => ({
  review_id: number,
  id: number,
  message_id: `M-${number}`,
  source: 'sms',
  text: `Text ${number}`,
  received_at: '2026-07-20T07:30:00+05:30',
  reason: 'declined',
  details: null,
  draft_transcript: null,
  recording: null,
  ...changes,
})
const nothingWaits = {
  count: 0,
  items: [],
  no_facts_count: 0,
  no_facts: [],
  still_reading: { count: 0, oldest_since: null },
}

function show(waiting) {
  const shown = { ...state, waiting: { ...nothingWaits, ...waiting } }
  global.fetch = vi.fn(async (path, options) => {
    if (options) sent.push([path, JSON.parse(options.body)])
    return { ok: true, json: async () => shown, blob: async () => new Blob(['x']) }
  })
  render(<App />)
}

test('waiting messages show how long they waited and never a guessed urgency', async () => {
  const items = [1, 2, 3, 4, 5, 6].map((n) => waitingItem(n, n === 1 ? { text: '<b>Help</b>' } : {}))
  show({ count: 120, items })
  const box = within(await screen.findByRole('region', { name: 'Messages waiting for a person: 120' }))
  expect(box.getByText('<b>Help</b>')).toBeTruthy()
  expect(box.getAllByText('Waiting 1 h 5 min').length).toBe(5)
  expect(box.getAllByText('Urgency not known').length).toBe(5)
  await userEvent.click(box.getByRole('button', { name: 'Show 1 more' }))
  expect(box.getByText('Text 6')).toBeTruthy()
  expect(box.getByText('114 more will show when these are answered.')).toBeTruthy()
})

test('a voice note shows its draft as a draft, and a damaged recording says so', async () => {
  const note = { source: 'voice_note', text: null, reason: 'check_transcript', draft_transcript: 'Boat' }
  show({ count: 1, items: [waitingItem(7, { ...note, recording: '/messages/7/recording' })] })
  const box = within(await screen.findByRole('article', { name: 'Waiting message M-7' }))
  expect(box.getByText(/draft, which may be wrong/)).toBeTruthy()
  global.fetch = vi.fn(async () => ({ ok: false, json: async () => ({ detail: 'It is damaged.' }) }))
  await userEvent.click(box.getByRole('button', { name: 'Play voice note' }))
  expect(global.fetch).toHaveBeenCalledWith('/api/messages/7/recording')
  expect((await box.findByRole('alert')).textContent).toMatch(/It is damaged/)
})

test('messages that take too long, or that have no facts, are pointed out', async () => {
  show({
    no_facts_count: 1,
    no_facts: [waitingItem(8, { reason: 'no_facts' })],
    still_reading: { count: 2, oldest_since: '2026-07-20T08:20:00+05:30' },
  })
  expect(await screen.findByText(/still working on 2 messages/)).toBeTruthy()
  expect(screen.getByText(/15 min. That is too long/)).toBeTruthy()
  expect(screen.getByText('The AI found no facts in these (1)')).toBeTruthy()
})

test('facts left blank are sent as not known', async () => {
  show({ count: 1, items: [waitingItem(3, {})] })
  await userEvent.type(await screen.findByLabelText('Your name'), 'Asha')
  await userEvent.click(screen.getByRole('button', { name: 'Fill in the facts' }))
  const save = screen.getByRole('button', { name: 'Save these facts' })
  expect(save.disabled).toBe(true)
  await userEvent.type(screen.getByLabelText(/Where are they/), 'near the jetty')
  await userEvent.type(screen.getByLabelText('People, at least'), '0')
  await userEvent.selectOptions(screen.getByLabelText('Someone aged 60 or over?'), 'No')
  await userEvent.click(screen.getByLabelText('rescue'))
  await userEvent.click(save)
  expect(sent).toEqual([
    [
      '/api/review/3',
      {
        outcome: 'filled_in',
        reports: [
          {
            people_min: 0,
            people_max: null,
            has_children: null,
            has_elderly: false,
            has_limited_mobility: null,
            place_words: ['near the jetty'],
            needs: ['rescue'],
            danger: null,
          },
        ],
        resolved_by: 'Asha',
      },
    ],
  ])
})

test('a voice note is saved only after it was played to the end', async () => {
  URL.createObjectURL = () => 'blob:x'
  URL.revokeObjectURL = () => {}
  const note = { source: 'voice_note', text: null, reason: 'check_transcript', draft_transcript: 'Vote' }
  show({ count: 1, items: [waitingItem(7, { ...note, recording: '/messages/7/recording' })] })
  await userEvent.type(await screen.findByLabelText('Your name'), 'Asha')
  await userEvent.click(screen.getByRole('button', { name: 'Write what you hear' }))
  const save = () => screen.getByRole('button', { name: 'Save these words' })
  expect(save().disabled).toBe(true)
  expect(screen.getByRole('button', { name: 'Nothing to report' }).disabled).toBe(true)
  await userEvent.click(screen.getByRole('button', { name: 'Play voice note' }))
  fireEvent.ended(await screen.findByLabelText('Voice note'))
  const words = screen.getByLabelText(/What do you hear/)
  expect(words.value).toBe('Vote')
  await userEvent.clear(words)
  await userEvent.type(words, 'Boat')
  await userEvent.click(save())
  expect(sent).toEqual([
    ['/api/review/7', { outcome: 'heard', text: 'Boat', resolved_by: 'Asha' }],
  ])
})

test('answering a message without a name sends nothing', async () => {
  show({ count: 1, items: [waitingItem(3, {})] })
  await userEvent.click(await screen.findByRole('button', { name: 'Let the computer try again' }))
  expect(sent).toEqual([])
  expect(screen.getByRole('alert').textContent).toMatch(/name first/)
})

test('a new voice note is announced without words', async () => {
  const note = { message_id: 'V-01', text: null, received_at: state.now }
  global.fetch = vi.fn(async () => ({ ok: true, json: async () => ({ ...state, newest_message: note }) }))
  render(<App />)
  expect(await screen.findByText('A voice note, V-01. Listen to it below.')).toBeTruthy()
})

function playback(replay) {
  const shown = { ...state, replay: { ...state.replay, seconds_to_next: 60, ...replay } }
  global.fetch = vi.fn(async (path, options) => {
    if (options) sent.push([path, JSON.parse(options.body)])
    if (path === '/api/next-message') shown.replay = { ...shown.replay, number: shown.replay.number + 1 }
    return { ok: true, json: async () => ({ ...shown }) }
  })
  render(<App />)
}
const arrived = () => sent.filter(([path]) => path === '/api/next-message').length

test('messages arrive by themselves after the real gap, until paused', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    playback()
    fireEvent.click(await screen.findByRole('button', { name: 'Let them arrive' }))
    await act(() => vi.advanceTimersByTimeAsync(50_000))
    expect(arrived()).toBe(0)
    await act(() => vi.advanceTimersByTimeAsync(11_000))
    expect(arrived()).toBe(1)
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    await act(() => vi.advanceTimersByTimeAsync(200_000))
    expect(arrived()).toBe(1)
  } finally {
    vi.useRealTimers()
  }
})

test('a decision made meanwhile does not delay the next message', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    playback()
    fireEvent.change(await screen.findByLabelText('Your name'), { target: { value: 'Asha' } })
    fireEvent.click(screen.getByRole('button', { name: 'Let them arrive' }))
    await act(() => vi.advanceTimersByTimeAsync(40_000))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await act(() => vi.advanceTimersByTimeAsync(100)) // lets the page show the answer
    await act(() => vi.advanceTimersByTimeAsync(20_000))
    expect(arrived()).toBe(1)
  } finally {
    vi.useRealTimers()
  }
})

test('starting a practice over needs a second press', async () => {
  playback({ practice: 'Friends', can_practise: true })
  await userEvent.click(await screen.findByRole('button', { name: 'Start over' }))
  expect(sent).toEqual([])
  await userEvent.click(screen.getByRole('button', { name: 'Really delete my decisions?' }))
  expect(sent).toEqual([['/api/start-over', {}]])
})

test('a practice file is opened, and another file is refused', async () => {
  playback({ can_practise: true })
  const box = await screen.findByLabelText('Open a practice file')
  await userEvent.upload(box, new File(['hello'], 'a.json', { type: 'application/json' }))
  expect((await screen.findByText('This is not a practice file.'))).toBeTruthy()
  await userEvent.upload(box, new File(['{"practice":"F"}'], 'b.json', { type: 'application/json' }))
  await waitFor(() => expect(sent).toEqual([['/api/practice', { practice: 'F' }]]))
})
