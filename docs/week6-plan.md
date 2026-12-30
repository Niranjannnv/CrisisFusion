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

## Not connected yet

- **Real incidents.** The dashboard reads the invented sample day through `IncidentSource` in `planner/models.py`. Weeks 4 and 5 can supply the same fields from the database.
- **Priorities.** `planner/sample.py` holds a small stand-in for the Week 5 rules.
- **Saved approvals.** Decisions are kept in memory, so closing the program forgets them.
- **Login.** The approver's name is typed in, not proven.
