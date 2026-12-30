# CrisisFusion: a flood incident fusion research prototype. Not a live rescue tool.

CrisisFusion turns many messy flood messages into a checked list of incidents
and a suggested boat plan. A person must approve every dispatch. It uses
invented messages, some recorded by volunteers, and simulated boats only.

**Status:** the message API saves messages and puts them on the queue. Nothing
extracts facts from them yet.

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
| `GET /messages/{id}` | Show the original, its job status and its facts |
| `GET /status` | Count messages at each stage |

It accepts connections only from your own computer and has no login.

## Folders

| Folder | Holds |
| --- | --- |
| `api/` | FastAPI routes |
| `common/` | Code shared by the API and the workers |
| `workers/` | Extraction, location, matching, verification and speech to text |
| `planner/` | Priority rules and boat planning |
| `web/` | Dashboard |
| `db/` | Database image, first-time setup and table changes (`db/migrations/`) |
| `data/dev/` | Development messages and labels |
| `eval/` | Scoring scripts and results |
| `tests/` | Automated tests |
| `docs/decisions.md` | Important choices and why |

The final test set is deliberately kept outside this repository.
Project rules are in [CLAUDE.md](CLAUDE.md).
