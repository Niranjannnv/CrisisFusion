# Planner

Suggests boats and guards every dispatch. The design and its guesses are in [docs/week6-plan.md](../docs/week6-plan.md).

| File | Job |
| --- | --- |
| `models.py` | The facts about incidents and boats, and `IncidentSource`, which supplies the incidents |
| `routes.py` | The invented water network and the shortest open route |
| `plan.py` | Chooses boats with OR-Tools. It can only suggest |
| `desk.py` | Records what people decide. The only place a dispatch is made |
| `saved.py` | Incidents and decisions from the database |
| `demo.py` | The whole system in one window: `python -m planner.demo` |
| `practice.py` | Checks a practice file, and collects what happened for scoring |
| `sample.py`, `sample_day.json` | The invented boats, and a sample morning that needs no database |
| `server.py` | Serves the dashboard: `python -m planner.server` |
