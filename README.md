# CrisisFusion

A flood incident fusion research prototype. **Not a live rescue tool.**

In a flood, many messages arrive about the same few emergencies. They repeat each
other, disagree, and mix English, Malayalam and Hindi. CrisisFusion turns them into
a list of incidents, each with its evidence, and suggests which boat should go
where. A person must approve every boat.

All messages and boats are invented, and approving a boat sends nothing.

![The dashboard: a new urgent message has just moved Boat 2 to a school in Champakulam, and the boat plan waits for a person to approve or reject it](docs/images/dashboard.png)

## How it works

```mermaid
flowchart TD
    text[Text message] --> api[Message API]
    voice[Voice note] --> api
    api -- text --> facts["Take out the facts<br/>Claude or saved replies"]
    api -. voice note .-> draft["Draft the words<br/>free speech model"]
    draft --> review{{"Person checks"}}
    review --> facts
    facts -. answer fails the checks .-> review
    facts --> place["Find the place<br/>rules and a saved map"]
    place --> group["Group into incidents<br/>rules"]
    group -. unsure .-> question{{"Person answers:<br/>same people?"}}
    question --> group
    group --> priority["Set the priority<br/>rules"]
    priority --> plan["Suggest boats<br/>OR-Tools"]
    plan --> approve{{"Person approves<br/>or rejects"}}
```

The six-sided boxes are people. Claude only takes facts out of messages. Written
rules decide the place, the incident and the priority, so each result can be
explained.

- An original message can never be changed. The database refuses it.
- Every fact from Claude needs a quote that is really in the message. What the
  message does not say stays empty.
- Every merge keeps its reason and evidence, and can be undone.
- Only a person can approve a boat or call a report false.

More in [docs/architecture.md](docs/architecture.md).

## What works, and what is not known yet

| Part | State |
| --- | --- |
| Whole path from message to approval | Works with prepared replies |
| 10,000 messages, with programs killed on the way | [Nothing lost or counted twice](eval/results/load-stops.md) |
| Grouping into incidents | [Provisional](eval/results/incident-matching-practice-rules-1.md): 0 wrong merges in 29, but 30 of 59 duplicates were not joined. A person is asked about 26 of those 30 |
| Priority | [Provisional](eval/results/priority-practice-rules-1.md): 0 of 11 urgent incidents missed. 3 of 6 others were marked urgent |
| Taking out facts with Claude | **Not measured.** It costs money and is on hold |
| Finding places | **Not measured.** The true places are still being checked |
| Voice notes | Tried with computer voices only, never a real person |
| Final test on unseen messages | Not run |

"Provisional" means that nobody has checked the answers yet and the sample is small.
Read [docs/limitations.md](docs/limitations.md) before using any of these numbers.

## Try it

One window runs everything, with 14 invented messages and prepared replies. It is
free, and nothing calls Claude.

### In your browser, with nothing to install

GitHub Codespaces lends you a computer for this. You need a GitHub account.

1. Open <https://codespaces.new/Niranjannnv/CrisisFusion?quickstart=1> and press the
   green button. The first start takes several minutes.
2. An editor opens, with a black text window at the bottom. When that says "Ready", the
   dashboard opens in a new tab. If it does not, click the link in the text window.
3. When you are done, open <https://github.com/codespaces>, press the three dots beside
   the copy and choose **Stop codespace**. **Delete** removes it with its messages.

Only you can open the page. A free account has
[a monthly allowance](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).
Without a saved payment method, GitHub blocks more use instead of charging. GitHub also
stops the copy after about 30 minutes without use, and your decisions are kept.

### On your own computer

You need [Docker Desktop](https://docs.docker.com/desktop/),
[Python](https://www.python.org/downloads/) (tested with 3.13) and
[Git](https://git-scm.com/downloads). The first start takes several minutes.

**Windows, with a double-click.**

This way has not been tried on a real Windows computer yet.

1. Get the project once: `git clone https://github.com/Niranjannnv/CrisisFusion.git`
2. Open Docker Desktop and wait until it says "Engine running".
3. Double-click **Start demo** in the project folder. The page opens in your browser.
4. To stop, double-click **Stop demo**. Your decisions are kept.

If something is missing, the window says what to do. "Start demo" also gets the
newest version of the project each time.

**Mac or Linux, or with commands.**

First follow [Start the database and queue](#start-the-database-and-queue) and
[Install the Python packages](#install-the-python-packages). Then:

1. Start it: `python -m planner.demo`
2. Open <http://127.0.0.1:8010>.
3. Stop it with Ctrl+C. Your decisions are kept.

### What to do on the page

1. Type your name at the top right. Every decision needs one.
2. Press **Next message** until 08:05. The urgent message D-07 takes Boat 2 from
   another group.
3. Press **Approve** or **Reject** beside a suggested boat.
4. Open **Could these be the same people?** and answer a question. "Same people"
   merges two incidents, and you can undo it under "Decisions so far".
5. At 08:50, open the incident with D-10 and press **Undo merge of D-10**.
6. Under the map, mark a water route as blocked and watch the plan change.
7. In **Messages waiting for a person**, R-01 is a message whose prepared answer is
   wrong on purpose. Press **Fill in the facts** and enter what it says.
8. The last message, V-01, is a voice note. Play it to the end, press **Write what you
   hear** and correct the draft. "വോട്ട്" (vote) should be "ബോട്ട്" (boat), and "മുട്ടാല"
   should be "മുട്ടാർ" (Muttar). A prepared answer exists only for the exact words in
   `data/dev/demo_day.json`. With any other words the message comes back, and you fill
   in the facts yourself.

**Let them arrive** plays the messages by itself, with the same gaps as on the day or
faster. Under **Practice flood** you can open a file of your own made-up messages, and
save everything that happened as a file.

**Start over** deletes only the demo's own database, or the open practice's, and never your
main one.

## Set up with commands

Run these in a terminal, from the project folder:

```
git clone https://github.com/Niranjannnv/CrisisFusion.git
cd CrisisFusion
```

### Start the database and queue

1. Make your own settings file: `cp .env.example .env`
2. Open `.env` and replace `change-me` in both places with one password of your
   own. Use only letters and numbers.
3. With Docker Desktop open, start both: `docker compose up -d --build --wait`

Stop them with `docker compose down`. Your data is kept. Adding `-v` to that command
permanently deletes the local database and queue.

The password is set the first time the database starts. Changing it in `.env` later
does not change the existing database.

### Install the Python packages

1. Make a private space for them: `python3 -m venv .venv`
   (Windows: `py -3 -m venv .venv`)
2. Switch it on: `source .venv/bin/activate`
   (Windows PowerShell: `.venv\Scripts\Activate.ps1`)
3. Install them: `python -m pip install -r requirements.txt`

Switch `.venv` on again in every new terminal.

### Run the tests

`python -m pytest`

It takes about a minute and a half and needs the database and queue. The tests make
and remove their own database, so they do not touch your data. Two voice tests are
skipped unless the [voice packages](docs/running-each-part.md#add-voice-notes) are
installed.

### Go further

- [Run each part on its own](docs/running-each-part.md): the message API, the
  workers, voice notes, and using Claude, which costs money.
- [Measure it](eval/README.md): accuracy, load and crash tests.

## Folders

| Folder | Holds |
| --- | --- |
| `api/` | Message, review and incident routes (FastAPI) |
| `common/` | Code shared by the API, the workers and the planner |
| `workers/` | Extraction, places, matching and speech to text |
| `planner/` | Boat planning, approvals, the dashboard's server and the demo |
| `web/` | Dashboard (React and Leaflet) |
| `windows/` | The program behind "Start demo" and "Stop demo" |
| `db/` | Database image and table changes (`db/migrations/`) |
| `data/dev/` | Invented development messages and their answers |
| `data/map/` | Named places in Alappuzha |
| `eval/` | Scoring scripts and results |
| `tests/` | Automated tests |
| `docs/` | Design, plans and [important choices](docs/decisions.md) |

The final test set is deliberately kept outside this repository. Project rules are
in [CLAUDE.md](CLAUDE.md).

Map data © OpenStreetMap contributors and Overture Maps Foundation, under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
