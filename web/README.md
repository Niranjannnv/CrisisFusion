# Web

The React and Leaflet dashboard. To open it, follow "Open the dashboard" in the [main README](../README.md). You do not need Node.js for that, because the finished page is saved in `built/`.

To change it, install [Node.js](https://nodejs.org) 22 or newer. In this folder:

```powershell
npm ci
npm test
npm run build
```

Commit `built/` together with the source. A Python test fails if they do not match. While editing, `npm run dev` shows changes at once, if `python -m planner.server` is also running.

`src/basemap.json` is a simplified outline of water and the district, © OpenStreetMap contributors and Overture Maps Foundation, under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
