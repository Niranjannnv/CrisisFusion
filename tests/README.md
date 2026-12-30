# Tests

Automated checks, run with pytest. They use saved model replies, so they do not call the Claude API. The database must be running.

The planner and dashboard tests (`test_plan.py`, `test_desk.py`, `test_dashboard_server.py`) need no database.
