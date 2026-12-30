# Tests

Automated checks, run with pytest. They use saved model replies, so they do not call the Claude API. The database must be running.

`test_voice.py` replaces the speech model. Two of its tests open real sound files and are skipped unless `requirements-voice.txt` is installed.

The planner and dashboard tests (`test_plan.py`, `test_desk.py`, `test_dashboard_server.py`) need no database. `test_demo.py` runs the whole path from message to approval and needs the database and the queue.
