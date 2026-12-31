# Run each part on its own

The demo in the [README](../README.md) runs everything in one window. This page starts
each program separately, on your main database. Everything is free except where it
says otherwise.

First [start the database and queue](../README.md#start-the-database-and-queue) and
[install the packages](../README.md#install-the-python-packages). Then, once:

1. Create or update the tables: `python -m alembic upgrade head`
2. Load the map: `python -m workers.map_data load`

Repeat both after getting a newer version of the project. Each program below needs its
own terminal, in the project folder, with `.venv` switched on. Stop each with Ctrl+C.

| Program | Command |
| --- | --- |
| Message API | `uvicorn --factory api.main:start` |
| Extraction worker, free | `python -m workers.extraction --saved-replies data/dev/saved_replies.json` |
| Location worker | `python -m workers.location` |
| Incident worker | `python -m workers.incidents` |
| Dashboard | `python -m planner.server --database` |

The API page is <http://127.0.0.1:8000/docs>, where each action has a "Try it out"
button. The dashboard is <http://127.0.0.1:8010>, so stop the demo first. Both accept
connections only from your own computer and have no login.

Without Docker, `python -m planner.server` alone shows a sample morning. It saves
nothing.

## Send a message

1. On the API page, open `POST /messages` and send this. `source` is `sms`,
   `whatsapp`, `web_form` or `phone_call`, and each message needs its own `message_id`:

   ```json
   {
     "message_id": "T-1",
     "source": "sms",
     "text": "Stuck near the old temple, water rising. My father is 74 and can't walk. Please send a boat.",
     "received_at": "2026-12-31T08:00:00+05:30"
   }
   ```

2. The answer holds an `id`. Look it up with `GET /messages/{id}` to see the facts and
   the possible places.
3. After a few seconds the incident is in `GET /incidents` and on the dashboard. It gets
   no boat, because "the old temple" has no name that is on the map.

The free worker only knows the texts in `data/dev/saved_replies.json`. Any other text
goes to review. The last message in that file has a made-up people count on purpose,
so it is refused and goes to review too. So does the "Thank you" message, because it holds
no facts. Three of them name real landmarks.

| Action | What it does |
| --- | --- |
| `POST /messages` | Save a text message and queue it |
| `POST /voice-notes` | Save a recording |
| `GET /messages/{id}` | Show the original, its job status and its facts |
| `GET /messages/{id}/recording` | Listen to a recording |
| `GET /status` | Count messages at each stage |
| `GET /review` | List messages that need a person, and why |
| `POST /review/{review_id}/resolve` | Record what the person decided |
| `POST /review/retry-unavailable` | Try again for every message that failed in an outage |

## Resolve a message in review

The dashboard has buttons for this. On the API page, find its `review_id` with `GET /review`, then send one of these to
`POST /review/{review_id}/resolve`:

- **Fill in the facts.** Leave out anything the message does not say:
  `{"outcome": "filled_in", "resolved_by": "your name", "reports": [{"place_words": ["near the bridge"], "danger": 2}]}`
- **Try again:** `{"outcome": "try_again", "resolved_by": "your name"}`. Not for a message
  in which the model found no facts, because it would give the same answer.
- **Nothing to extract:**
  `{"outcome": "nothing_to_extract", "resolved_by": "your name", "note": "Only a thank you"}`

## Work with incidents

| Action | What it does |
| --- | --- |
| `GET /incidents` | List incidents, most urgent first |
| `GET /incidents/{id}` | One incident, with its messages, evidence and every merge |
| `GET /questions` | Pairs of messages that may be about the same people |
| `POST /questions/{id}/answer` | Say "same" (this merges them) or "different" |
| `POST /incidents/links/{link_id}/undo` | Undo one merge, saying who and why |
| `POST /incidents/{id}/merge` | Put two incidents together yourself |
| `POST /incidents/{id}/decide` | Mark an incident false, closed or open again |

## Add voice notes

A free speech model on your computer drafts the words of a Malayalam recording, and a
person checks them. Use invented messages only. The design is in
[voice-plan.md](voice-plan.md).

1. Install its packages: `python -m pip install -r requirements-voice.txt`
2. Download the model (1.5 GB) once: `python -m workers.transcription --download`
3. Start the worker in its own terminal: `python -m workers.transcription`
4. On the API page, send a recording with `POST /voice-notes`.
5. Find it in `GET /review`. Listen with `GET /messages/{id}/recording`, then send what
   you hear to `POST /review/{review_id}/resolve`:
   `{"outcome": "heard", "resolved_by": "your name", "text": "..."}`

After that it is handled like a typed message.

## Use Claude, which costs money

1. Set a low monthly spending limit in the [Claude Console](https://platform.claude.com).
2. Put your key in `.env` as `ANTHROPIC_API_KEY`.
3. Start the extraction worker without saved replies: `python -m workers.extraction`

Every message now costs a little money, and its text is sent to Anthropic. If the key is
wrong or the limit is reached, the worker pauses and no message is lost.
