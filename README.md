# CrisisFusion: a flood incident fusion research prototype. Not a live rescue tool.

CrisisFusion turns many messy flood messages into a checked list of incidents
and a suggested boat plan. A person must approve every dispatch. It uses
invented messages, some recorded by volunteers, and simulated boats only.

**Status:** the message API saves and queues messages, and the extraction worker
checks and stores the facts. The location worker finds possible places on a map. A person can resolve anything it could not extract.
The worker uses saved example replies for now, so nothing calls Claude and
running it is free.

## Start the database and queue

You need [Docker Desktop](https://docs.docker.com/desktop/) installed and
running. In a terminal, from this folder:

1. Make your own settings file: `cp .env.example .env`
2. Open `.env` and replace `change-me` in both places with your own password.
3. Start everything: `docker compose up -d --build --wait`
4. Check it: `docker compose ps` should show `db` and `redis` as healthy.

Stop with `docker compose down`. Your data is kept. Adding `-v` to that command
permanently deletes the local database and queue.

The database password is set the first time it starts. Changing it in `.env`
later does not change the existing database.

## Create the tables and run the tests

You need Python installed (tested with 3.13), and the database running. In a
terminal, from this folder:

1. Make a private space for Python packages: `python3 -m venv .venv`
2. Switch it on: `source .venv/bin/activate`
   (Windows PowerShell: `.venv\Scripts\Activate.ps1`)
3. Install the packages: `pip install -r requirements.txt`
4. Create or update the tables: `alembic upgrade head`
5. Run the tests: `python -m pytest`

The tests create and remove their own database, called `crisisfusion_test`, so
they do not touch your data.

## Run the message API

With the database and queue running, the tables created and `.venv` switched on:

1. Start it: `uvicorn --factory api.main:start`
2. Open <http://127.0.0.1:8000/docs> in a browser. Each action has a
   "Try it out" button.
3. Stop it with Ctrl+C.

| Action | What it does |
| --- | --- |
| `POST /messages` | Save a text message and queue it |
| `POST /voice-notes` | Save a recording |
| `GET /messages/{id}/recording` | Listen to a recording |
| `GET /messages/{id}` | Show the original, its job status and its facts |
| `GET /status` | Count messages at each stage |
| `GET /review` | List messages that need a person, and why |
| `POST /review/{review_id}/resolve` | Record what the person decided |
| `POST /review/retry-unavailable` | Try again for every message that failed in an outage |

It accepts connections only from your own computer and has no login.

## Run the extraction worker

Leave the API running, open a second terminal in this folder and switch on
`.venv` there too. To try it without Claude, at no cost:

1. Start it:
   `python -m workers.extraction --saved-replies data/dev/saved_replies.json`
2. On the API page, send a message whose text is copied from
   `data/dev/saved_replies.json`.
3. Look it up with `GET /messages/{id}` to see the facts.
4. Stop the worker with Ctrl+C.

The last message in that file has a made-up people count on purpose, so it is
refused and goes to review. So does any text that is not in the file.

To use Claude, put your key in `.env` as `ANTHROPIC_API_KEY`, with a low monthly
spending limit set in the [Claude Console](https://platform.claude.com). Then run
`python -m workers.extraction`. Every message now costs a little money. If the key
is wrong or the limit is reached, the worker pauses and no message is lost.

## Add voice notes

A free speech model on your computer drafts the words of a Malayalam recording,
and a person checks them. Use invented messages only. The design is in
[docs/voice-plan.md](docs/voice-plan.md).

1. Install its packages: `python -m pip install -r requirements-voice.txt`
2. Download the model (1.5 GB) once: `python -m workers.transcription --download`
3. Update the tables: `python -m alembic upgrade head`
4. Start the worker in its own terminal: `python -m workers.transcription`
5. On the API page, send a recording with `POST /voice-notes`.
6. Find it in `GET /review`. Listen with `GET /messages/{id}/recording`, then send
   what you hear to `POST /review/{review_id}/resolve`:
   `{"outcome": "heard", "resolved_by": "your name", "text": "..."}`

After that it is handled like a typed message.

## Find the places

The location worker looks up the place words of every saved report on the free
district map. It never calls Claude.

1. Load the map once: `python -m workers.map_data load`
2. Start the worker in its own terminal: `python -m workers.location`
3. Look a message up with `GET /messages/{id}`. Each report now has a `location`
   with up to three possible places, or a note saying why there are none.

Three messages in `data/dev/saved_replies.json` name real landmarks.

## Group messages into incidents

The incident worker puts reports about the same people together and gives each
incident a priority. It uses fixed rules and never calls Claude. The design is in
[docs/incidents-plan.md](docs/incidents-plan.md).

1. Update the tables: `python -m alembic upgrade head`
2. Start the worker in its own terminal: `python -m workers.incidents`
3. On the API page, try these:

| Action | What it does |
| --- | --- |
| `GET /incidents` | List incidents, most urgent first |
| `GET /incidents/{id}` | One incident, with its messages, evidence and every merge |
| `GET /questions` | Pairs of messages that may be about the same people |
| `POST /questions/{id}/answer` | Say "same" (this merges them) or "different" |
| `POST /incidents/links/{link_id}/undo` | Undo one merge, saying who and why |
| `POST /incidents/{id}/merge` | Put two incidents together yourself |
| `POST /incidents/{id}/decide` | Mark an incident false, closed or open again |

## Measure accuracy

`python -m eval.incident_matching` and `python -m eval.priority_check` run free.

`python -m eval.extraction_accuracy practice --limit 5` asks Claude about 5
development messages and shows how each field did. This costs money. See
[eval/README.md](eval/README.md) for the full order.

## Resolve a message in review

Find its `review_id` with `GET /review`, then send one of these to
`POST /review/{review_id}/resolve`:

- **Fill in the facts.** Leave out anything the message does not say:
  `{"outcome": "filled_in", "resolved_by": "your name", "reports": [{"place_words": ["near the bridge"], "danger": 2}]}`
- **Try again:** `{"outcome": "try_again", "resolved_by": "your name"}`
- **Nothing to extract:**
  `{"outcome": "nothing_to_extract", "resolved_by": "your name", "note": "Only a thank you"}`

## Try the whole system

One window runs everything: messages go in, incidents form, a boat plan appears,
and you approve or reject it. It uses 12 invented messages with prepared replies,
so nothing calls Claude and it is free.

On Windows you need [Python](https://www.python.org/downloads/) and
[Docker Desktop](https://docs.docker.com/desktop/):

1. Open Docker Desktop and wait until it says "Engine running".
2. Double-click **Start demo** in the project folder. The first time takes several
   minutes. The page then opens in your browser.
3. To stop, double-click **Stop demo**. Your decisions are kept.

If something is missing, the window says what to do. "Start demo" also gets the
newest version of the project from GitHub each time.

<details><summary>With commands instead</summary>

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
docker compose up -d --build --wait
.venv\Scripts\python -m planner.demo
```

Go to <http://127.0.0.1:8010>. Press Ctrl+C to stop.

</details>

On the page:

1. Type your name at the top right. Every decision needs one.
2. Press **Next message** until 08:05. The urgent message D-07 takes Boat 2 from
   another group.
3. Press **Approve** or **Reject** beside a suggested boat. Nothing is really sent.
4. Open **Could these be the same people?** and answer a question. "Same people"
   merges two incidents, and you can undo it under "Decisions so far".
5. At 08:50, open the incident with D-10 and press **Undo merge of D-10**.
6. Under the map, mark a water route as blocked and watch the plan change.

Stop the program and start it again: your approvals are still there. **Start over**
deletes the demo's own database, `crisisfusion_demo`, and never your main one.

There are two other ways to open the dashboard:

- `.venv\Scripts\python -m planner.server` shows a sample morning without Docker.
  It saves nothing.
- `.venv\Scripts\python -m planner.server --database` shows the incidents in your
  main database, while the API and the three workers run in windows of their own.
  Run `.venv\Scripts\python -m alembic upgrade head` once before it.

## Folders

| Folder | Holds |
| --- | --- |
| `windows/` | The program behind "Start demo" and "Stop demo" |
| `api/` | FastAPI routes |
| `common/` | Code shared by the API and the workers |
| `workers/` | Extraction, location, matching, verification and speech to text |
| `planner/` | Boat planning, approvals and the dashboard's server |
| `web/` | Dashboard |
| `db/` | Database image, first-time setup and table changes (`db/migrations/`) |
| `data/dev/` | Development messages and labels |
| `data/map/` | Named places in Alappuzha, from OpenStreetMap |
| `eval/` | Scoring scripts and results |
| `tests/` | Automated tests |
| `docs/decisions.md` | Important choices and why |

The final test set is deliberately kept outside this repository.
Project rules are in [CLAUDE.md](CLAUDE.md).
