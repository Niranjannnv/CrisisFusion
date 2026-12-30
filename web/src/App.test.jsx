import { cleanup, render, screen, within } from '@testing-library/react'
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
