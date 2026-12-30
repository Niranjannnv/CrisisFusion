# Planner

Suggests boats and guards every dispatch. The design and its guesses are in [docs/week6-plan.md](../docs/week6-plan.md).

| File | Job |
| --- | --- |
| `models.py` | The facts about incidents and boats, and `IncidentSource`, where real incidents will connect |
| `routes.py` | The invented water network and the shortest open route |
| `plan.py` | Chooses boats with OR-Tools. It can only suggest |
| `desk.py` | Records what people decide. The only place a dispatch is made |
| `sample.py`, `sample_day.json` | An invented morning, used until Weeks 4 and 5 are connected |
| `server.py` | Serves the dashboard: `python -m planner.server` |
