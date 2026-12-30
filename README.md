# CrisisFusion: a flood incident fusion research prototype. Not a live rescue tool.

CrisisFusion turns many messy flood messages into a checked list of incidents
and a suggested boat plan. A person must approve every dispatch. It uses
invented messages, some recorded by volunteers, and simulated boats only.

**Status:** starting structure only. No features are built yet.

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

## Folders

| Folder | Holds |
| --- | --- |
| `api/` | FastAPI routes |
| `workers/` | Extraction, location, matching, verification and speech to text |
| `planner/` | Priority rules and boat planning |
| `web/` | Dashboard |
| `db/` | Database image and first-time setup |
| `data/dev/` | Development messages and labels |
| `eval/` | Scoring scripts and results |
| `tests/` | Automated tests |
| `docs/decisions.md` | Important choices and why |

The final test set is deliberately kept outside this repository.
Project rules are in [CLAUDE.md](CLAUDE.md).
