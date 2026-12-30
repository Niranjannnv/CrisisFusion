import { Tag } from './PlanPanel.jsx'
import { people, place } from './words.js'

const order = (a, b) =>
  (a.state === 'closed') - (b.state === 'closed') ||
  (a.priority ?? 0) - (b.priority ?? 0) ||
  a.first_message_at.localeCompare(b.first_message_at)

export default function IncidentList({ state, pick, selected }) {
  return (
    <section aria-labelledby="incidents-title">
      <h2 id="incidents-title">Incidents</h2>
      <ul>
        {[...state.incidents].sort(order).map((incident) => (
          <li key={incident.incident_id}>
            <button
              className="pick"
              aria-pressed={incident.incident_id === selected}
              onClick={() => pick(incident.incident_id)}
            >
              <Tag incident={incident} /> <strong>{incident.incident_id}</strong> {place(incident)}
              <br />
              <span className="soft">
                {people(incident)}, {incident.messages.length}{' '}
                {incident.messages.length === 1 ? 'message' : 'messages'}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
