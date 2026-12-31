// Turns the server's values into words. Unknown values are shown as not stated.
export const NEEDS = {
  rescue: 'rescue',
  medical: 'medical help',
  medicine: 'medicine',
  food_water: 'food or water',
  shelter: 'shelter',
}
export const ROLES = {
  first_report: 'First report',
  duplicate: 'Repeat',
  update: 'Update',
  correction: 'Correction',
}
const SOURCES = {
  sms: 'SMS',
  whatsapp: 'WhatsApp',
  web_form: 'web form',
  phone_call: 'phone call',
  voice_note: 'voice note',
}

export const clock = (time) =>
  new Date(time).toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Kolkata',
  })

export const place = (incident) => incident?.place_name || 'Place not stated'

export function people(incident) {
  const { people_min: low, people_max: high } = incident
  if (low == null && high == null) return 'number of people not known'
  if (low == null) return `up to ${high} people`
  if (high == null) return `at least ${low} people`
  if (low !== high) return `${low} to ${high} people`
  return low === 1 ? '1 person' : `${low} people`
}

export const needs = (incident) =>
  incident.needs.length ? incident.needs.map((need) => NEEDS[need] || need).join(', ') : null

export const yesNo = (value) => (value == null ? null : value ? 'Yes' : 'No')

export const from = (message) =>
  [clock(message.received_at), message.message_id, SOURCES[message.source] || message.source]
    .filter(Boolean)
    .join(' · ')

export const minutes = (n) =>
  n < 60 ? `${n} min` : `${Math.floor(n / 60)} h${n % 60 ? ` ${n % 60} min` : ''}`

// Whole minutes between two times, never below zero.
export const minutesSince = (then, now) =>
  Math.max(0, Math.floor((new Date(now) - new Date(then)) / 60000))

// Why an incident has its priority, with the messages that show it.
export function because(incident) {
  const reason = incident.priority_reason || ''
  const ids = incident.priority_message_ids.filter((id) => !reason.includes(id))
  const sentence = reason && !reason.endsWith('.') ? `${reason}.` : reason
  return ids.length ? `${sentence} From ${ids.join(', ')}.` : sentence
}
