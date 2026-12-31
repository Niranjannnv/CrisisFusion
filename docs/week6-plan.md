# Week 6 plan: boats and dashboard

**Status: built before review.** niranjan asked on 31 December 2026 for as much as possible to be built overnight. Nobody has approved this design yet, so every choice below is open.

**Goal:** suggest which boat should go to which incident, change the suggestion when information changes, and show it on a dashboard where a person approves or rejects. Done when a new urgent message visibly changes the suggested plan.

Everything runs free, on one computer, with invented messages and simulated boats.

## Steps

| Step | What | Where |
| --- | --- | --- |
| 1 | Boats, seats, water routes and the OR-Tools planner | `planner/models.py`, `planner/routes.py`, `planner/plan.py` |
| 2 | Invented sample day, and the approval desk that guards every dispatch | `planner/sample.py`, `planner/desk.py` |
| 3 | Small local server | `planner/server.py` |
| 4 | React and Leaflet dashboard | `web/` |
| 5 | Real incidents from Weeks 4 and 5, and saved decisions | `planner/saved.py`, table `boat_decisions` |
| 6 | The whole system in one window, with prepared messages | `planner/demo.py`, `data/dev/demo_day.json` |

## How the planner chooses

A boat goes to one group at a time. A group gets a second boat only if the first has too few seats. The planner settles these questions in order, and a later one can never undo an earlier one:

1. For priority 1: reach as many groups as possible, then seat as many people as possible, then prefer the groups that have waited longest.
2. The same for priority 2, then for priority 3.
3. Use the least travel time in total.

These incidents are never given a boat. They are listed for a person, with the reason:

- Danger or priority is not known.
- The place is not known, or is only a village.
- Nobody at the place has confirmed it.
- Danger is 0 or 1, so the people are safe for now. They may still need food or medicine.

If the number of people is unknown it stays unknown. The planner sends one boat and says that it may be too small.

## How dispatch is guarded

The planner can only suggest. A dispatch is created in one place, `Desk.approve`, which refuses unless:

- a person's name is given,
- that exact boat and incident are in the current plan, and
- the plan has not changed since the person's screen showed it.

New messages never create, move or cancel an approved dispatch. If the facts change afterwards, the dashboard shows a warning and a person decides. Every decision stays in the log, and undoing one adds a line instead of removing it.

## Choices and guesses for niranjan to check

1. A priority 1 group that needs two boats gets both before any priority 2 group gets one.
2. Among groups of equal priority, seating more people comes before waiting time. A small family could wait longer because of this.
3. A boat carries one group per trip, even with seats to spare.
4. An approved boat stays busy until a person takes the approval back. Return trips and second trips are not simulated.
5. Unconfirmed reports and village-only places get no boat until someone checks them. This matches the preview, and it could delay a real emergency.
6. The boats, their speed of 12 km/h and all water links are invented. The links join real village points in straight lines. They are not navigable routes.
7. A place more than 5 km from every village in the network counts as out of reach.

8. When two messages may be about the same people, both incidents can be given a boat. The suggestion says so, and the person decides.

## Real incidents and saved decisions

- `DatabaseDay` in `planner/saved.py` reads incidents and priorities through `common/pictures.py`, and changes merges through `common/incidents.py`. The dashboard, the API and the incident worker therefore follow the same rules.
- Table `boat_decisions` has one row for each decision and is never edited. An approval keeps what the person saw. The view `dispatches` lists approvals that nobody took back.
- The database also refuses an approval without a name, and a second approval for a boat that is already approved.
- A decision, any merge it changes and the check of the new plan are saved together or not at all.
- An approved boat follows its incident when the incident is merged or split.
- An approval is also refused if the facts behind the suggestion changed since the person saw it.

## What the demo does and does not show

It uses the real message API, queue, workers, matching and priority rules. Only Claude's replies and the speech model's draft of the one voice note are prepared. The 14 messages were written for the demo, and three were reworded so that the map rules could find their places. It shows that the parts work together, and says nothing about accuracy.

## Not connected yet

- **Boats.** The boats and water links are still the invented ones in `planner/sample_day.json`.
- **Outcomes.** The database does not record whether a rescue succeeded or when a boat is free again.
- **Login.** The approver's name is typed in, not proven.
