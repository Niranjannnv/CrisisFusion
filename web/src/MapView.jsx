import L from 'leaflet'
import { MapContainer, Marker, Polygon, Polyline, Tooltip, ZoomControl } from 'react-leaflet'
import basemap from './basemap.json'
import { place } from './words.js'

const CREDIT =
  '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, Overture'
const SIZE = 30

// Pins that would cover each other are moved sideways by whole pin widths.
function pin(text, kind, shift) {
  const span = document.createElement('span')
  span.textContent = text
  return L.divIcon({
    className: `pin ${kind}`,
    html: span,
    iconSize: [SIZE, SIZE],
    iconAnchor: [SIZE / 2 - shift * (SIZE + 2), SIZE / 2],
  })
}

const near = (a, b) => Math.abs(a[0] - b[0]) < 0.01 && Math.abs(a[1] - b[1]) < 0.01

export default function MapView({ state, selected, pick }) {
  const { incidents, boats, links, plan, dispatches } = state
  const shown = incidents.filter((i) => i.lat != null && i.lon != null && i.state === 'open')
  const placed = []
  const shift = (at) => {
    const n = placed.filter((other) => near(other, at)).length
    placed.push(at)
    return n
  }
  const boatAt = (id) => boats.find((b) => b.boat_id === id).position
  const missing = incidents.filter((i) => i.state === 'open' && (i.lat == null || i.lon == null))
  const bounds = links.flatMap((l) => l.points)

  return (
    <section aria-label="Map">
      <MapContainer
        className="map"
        bounds={bounds}
        boundsOptions={{ padding: [35, 35] }}
        zoomSnap={0.25}
        minZoom={9}
        maxZoom={15}
        scrollWheelZoom={false}
        zoomControl={false}
      >
        <ZoomControl position="topright" />
        <Polygon
          positions={basemap.water}
          className="water"
          pathOptions={{ stroke: false, fillOpacity: 1 }}
          attribution={CREDIT}
          interactive={false}
        />
        {links.map((l) => (
          <Polyline
            key={`${l.link_id} ${l.blocked}`}
            positions={l.points}
            className={l.blocked ? 'link blocked' : 'link'}
            pathOptions={{
              weight: l.blocked ? 5 : 2,
              dashArray: l.blocked ? '2 9' : null,
            }}
          >
            <Tooltip sticky>
              {l.ends.join(' to ')}
              {l.blocked && ', blocked'}
            </Tooltip>
          </Polyline>
        ))}
        {plan.suggestions.map((s) => (
          <Polyline
            key={`s ${s.boat_id} ${s.incident_id} ${plan.version}`}
            positions={s.points}
            className="suggested"
            pathOptions={{ weight: 5, dashArray: '10 8' }}
            interactive={false}
          />
        ))}
        {dispatches.map((d) => {
          const incident = shown.find((i) => i.incident_id === d.incident_id)
          return (
            incident && (
              <Polyline
                key={`d ${d.number}`}
                positions={[boatAt(d.boat_id), [incident.lat, incident.lon]]}
                className="approved"
                pathOptions={{ weight: 5 }}
                interactive={false}
              />
            )
          )
        })}
        {Object.entries(state.points).map(([name, point]) => (
          <Marker
            key={name}
            position={point}
            interactive={false}
            keyboard={false}
            icon={L.divIcon({ className: 'village', html: name, iconSize: [100, 16], iconAnchor: [50, -16] })}
          />
        ))}
        {shown.map((i) => {
          const at = [i.lat, i.lon]
          const look = `p${i.priority ?? 4} ${i.incident_id === selected ? 'selected' : ''}`
          const label = `${i.incident_id}, ${place(i)}, priority ${i.priority ?? 'not known'}`
          return (
            <Marker
              key={i.incident_id}
              position={at}
              icon={pin(i.incident_id.replace(/^(DAY|I)-/, '').replace(/ \/ .*/, '*'), look, shift(at))}
              title={label}
              alt={label}
              eventHandlers={{ click: () => pick(i.incident_id) }}
            />
          )
        })}
        {boats.map((b) => (
          <Marker
            key={b.boat_id}
            position={b.position}
            icon={pin(b.boat_id.replace('Boat ', 'B'), 'boat', shift(b.position))}
            title={`${b.boat_id}, ${b.seats} seats`}
            alt={`${b.boat_id}, ${b.seats} seats`}
            keyboard={false}
          />
        ))}
      </MapContainer>
      <p className="soft">
        Circles are incidents, and squares are boats. Dashed orange lines are suggestions, solid
        green lines are approved, and red dots are blocked routes. The routes are invented straight
        lines, not real channels.
      </p>
      {missing.length > 0 && (
        <p>Not on the map, because the place is unknown: {missing.map((i) => i.incident_id).join(', ')}</p>
      )}
    </section>
  )
}
