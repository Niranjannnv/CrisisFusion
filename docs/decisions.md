# Decisions

Important choices and the reasons for them, newest first.

## 2026-12-31: A practice flood is one file, and each file has its own database
niranjan's friends make up messages, and Claude prepares the facts in a chat, because paid
calls are on hold. A practice therefore says nothing about the app's own AI reading. The
friends' messages and recordings never go into this repository. The file is checked before
it is used. Opening it again continues that practice, and opening another deletes nothing.
Only "Start over", pressed twice, deletes a practice's decisions.

## 2026-12-31: The control room can run online, on GitHub Codespaces
niranjan chose this for the practice flood, because Docker does not run on their
computer yet and they do not want to type commands. It starts the same program as
"Start demo", so there is only one way of starting to look after. GitHub lets only the
owner open the page, and the server accepts that one address besides the local ones.

## 2026-12-31: Answer waiting messages on the dashboard
The API and the dashboard save answers through `common/reviews.py`, so both follow
the same rules. A voice note must be played to the end before its words are saved or
it is put aside, so that nobody accepts a draft unheard. Facts left blank stay null.
An answer never makes a dispatch.

## 2026-12-31: Show waiting messages on the dashboard, without guessing urgency
niranjan approved the plan. The longest wait comes first, and each message says
"urgency not known", because its facts have not been checked. A guess from single
words could make a person skip a quietly worded emergency. The page also counts
messages that are still being read, and warns when one has taken 10 minutes (a guess).

## 2026-12-31: A message without facts goes to a person
Before, it was marked as finished, joined no incident, and nobody was told. Now it
is on the review list with the reason `no_facts`, in a folded list of its own,
because many are harmless. The model's empty answer is kept. Trying again is
refused, because one set of instructions saves only one answer per message.

## 2026-12-31: Start the demo with a double-click
niranjan does not want to use PowerShell. "Start demo.bat" stays very small, and
the work is in `windows/launch.py`, because Python can be tested without Windows.

## 2026-12-31: A person checks every voice note before facts are taken from it
The speech model's drafts changed facts in testing, such as "no boat needed". The
draft is kept beside the person's version, and only the person's words go on. This
makes voice notes slower, so niranjan decides. See `docs/voice-plan.md`.

## 2026-12-31: Voice notes use a free Malayalam version of Whisper
`adalat-ai/ct2-whisper-medium-ml-rmft` made the fewest letter errors of three
models on a small test with computer voices. It runs on this computer. Real
voices have not been tested.

## 2026-12-31: Recordings are files named after their contents
The database keeps the name. A different recording gets a different name, so it
can never replace an original, and a damaged file is noticed.

## 2026-12-31: Weeks 4 and 5 were built before their plan was approved
niranjan asked for as much as possible to be finished overnight, to review the
next day. The plan and its open guesses are in `docs/incidents-plan.md`. Nothing
is merged until niranjan has reviewed it.

## 2026-12-31: Same landmark and number is a question, not a merge
Two families of 4 can live opposite one church. Something particular, such as a
yellow house or an owner's name, must agree as well. This gives people more
questions to answer, in exchange for fewer wrong merges.

## 2026-12-31: No embedding model for matching
BGE-M3 was tested and gave its highest scores to families who live beside the
same landmark, which is the mistake to avoid. Numbers are in
`docs/incidents-plan.md`. This differs from the 8-week plan, so niranjan decides.

## 2026-12-31: Only a person can call a report false
Software shows the contradiction and keeps the priority. One message saying "it is
fake" could be wrong or hostile, and would hide a real emergency.

## 2026-12-31: If messages disagree about a child, older or disabled person, say yes
The label guide leaves such facts empty. Here the disagreement is shown, but the
priority assumes help is needed, unless someone better placed says otherwise.

## 2026-12-31: A merge points at the report it was based on
Undoing it can then take out exactly what joined because of it. The database
itself refuses a merge without a reason and evidence, and a report cannot change
incident without one.

## 2026-12-31: Work out the priority when someone looks
Waiting time changes by itself, so a saved priority would go out of date. Merges,
undos and people's decisions are saved.

## 2026-12-31: A model's opinion never merges incidents
It is shown beside the question for a person. A message could be written to trick
a model into joining two families.

## 2026-12-31: The location worker looks in the database, not in a queue
It looks every 2 seconds for reports without a result, so nothing is lost if it
stops, and no second queue is needed. A result belongs to one version of the
rules and one map date. Better rules or a newer map add new results, and the old
ones stay. Without a map it waits, because saving "not on the map" would be wrong.

## 2026-12-31: How the matcher chooses, beyond the approved plan
The Week 3 plan sets the confidence levels. These smaller rules were chosen
while building, from the practice messages and a few made-up phrases:
- A landmark is in a village if its name says so, or if it is within 2 km of the
  village's point. The map itself does not say which village a landmark is in.
- Two places of the same type within 150 m are one answer, because the map often
  lists a place twice.
- "Edathua palli" can match a church carrying Edathua's name. A church that is
  only nearby is a low candidate and comes after the village.
- If the map says only "Mullakkal Temple", it is a medium match for "Mullakkal
  Bhagavathi temple".
- A short list of towns outside the district gives no candidates.
- A place more than 5 km from the named village is left out.
The distances and the limits for how alike two names must be are guesses.

## 2026-12-31: How the load test is set up
Chosen while building, for niranjan to review:
- It starts its own database and queue on other ports and removes them after, so
  killing them cannot touch real saved messages.
- Replies are made up on the computer and the API key is blanked, so it is free.
- 4 in every 100 messages fail on purpose: declined, always bad, bad once, busy
  once. This checks that failures are counted correctly too.
- The sender repeats a message until the API accepts it. A source that gives up
  while the API is down would lose that message, and we could not know.
- Services are killed without warning, not stopped politely, and stay down for
  10 seconds. The kill points and the reply times are guesses.

## 2026-12-31: niranjan accepted all 100 drafted answers
Every answer was marked right on the checking page, with no changes to the
rules. The marks were made in under 3 minutes, about 1.5 seconds each, so this
was a quick look and not a close reading. Say so wherever a score is reported,
until the scoring answers have been read again slowly.

## 2026-12-31: Decisions about boats are saved and never edited
`boat_decisions` has one row for each decision, and undoing one adds a row. The
database itself refuses an approval without a name or a second approval for the
same boat. Boats stay in a file because they are invented. Not yet approved by
niranjan.

## 2026-12-31: The demo has a database of its own
Original messages can never be deleted, so a demo in the main database would
leave its invented messages there for good. "Start over" deletes only
`crisisfusion_demo`.

## 2026-12-31: Week 6 choices, built before niranjan's review
niranjan asked for as much as possible to be built overnight, so the design in
`docs/week6-plan.md` is not approved yet. The main choices:
- OR-Tools settles one question at a time, most urgent priority first, so a less
  urgent group can never take a boat from a more urgent one.
- Only `Desk.approve` in `planner/desk.py` makes a dispatch. It needs a name and
  the exact suggestion on the person's screen. New messages never move an
  approved boat.
- The map is drawn from a saved outline and the water links are invented, so the
  dashboard works without internet or map services.
- The built web page is kept in `web/built/`, so opening the dashboard needs only
  Python. A test fails if it no longer matches its source.
- The sample day needs no database, and its decisions are lost when it closes.

## 2026-12-30: Compare names by sound, using our own short rules
Each name is rewritten by its sound, so "തകഴി" and "Thakazhy" match. Letters that
people swap when typing, such as t and d or p and b, become one letter. This
also makes some different names the same: Vathikadu and Vadikad are two villages
37 km apart. The matcher must therefore keep both as candidates and lower its
confidence. On the 526 villages with both an English and a Malayalam name, 471
(90%) come out identical. Those pairs were also used while writing the rules.

## 2026-12-30: Use one saved OpenStreetMap file for places
niranjan approved the Week 3 location plan. Alappuzha's named places are
downloaded once, free, into `data/map/alappuzha_places.json`, so matching and
tests need no internet and always use the same map. The file stays under
OpenStreetMap's own licence. Each place is a single point, even a long dam or
bridge, and places outside the district are missing.

## 2026-12-30: Whole incidents go to practice or to scoring, never both
100 development messages have drafted answers: 40 to improve the instructions
and 60 only for scoring. Messages about one incident repeat the same facts, so
splitting them would make the scores look better than they are. Low and medium
effort are compared on the practice messages, and only the winner is scored.
Claude wrote both the instructions and the drafted answers, and had seen all 100
messages, so a person must check the answers before any score counts.

## 2026-12-30: Rules used when drafting the answers
Each message is judged alone. Rescue is recorded only if the message asks for a
boat or for someone to come, or says people are stuck. People who are safe are
still counted, with danger 0. "Kids" and "grandmother" count as children and
elderly without an age. Oxygen is medical, not medicine. Rumours are recorded as
claimed. niranjan accepted them on 31 December 2026.

## 2026-12-30: The instructions name their own version
Each saved result holds a code made from the instructions' text and the effort
level. Changing either changes the code, so old and new results cannot be mixed.

## 2026-12-30: A person's facts need no evidence quotes
A person resolving a review item can leave evidence out. Numbers, needs and
danger are still checked, and copied phrases must still be in the message. The
name of whoever decided is typed in, not proven, because there is no login yet.

## 2026-12-30: Every extracted fact needs a quote from the message
A reply is refused if any quote or copied phrase is not in the original. Spacing
and the two ways of typing some Malayalam letters are ignored. This proves the
words exist, not that they were understood, so accuracy is still measured.

## 2026-12-30: A stopped worker's job is taken over after 3 minutes
The database records when a job was started. After 3 minutes another worker may
take it, and the first worker's late result is then ignored. A message that
stops the worker 5 times goes to review instead of being tried forever.

## 2026-12-30: The database, not the queue, records what is left to do
Redis only carries message IDs. If it is down, the message is still saved, and
the API checks every minute for jobs to queue. A job still waiting after 10
minutes is queued again, so an ID can appear twice. Workers must therefore check
that a job is still waiting before starting it.

## 2026-12-30: The database blocks changes to original messages
niranjan approved the Week 2 intake and extraction plan. Editing or deleting
rows in `messages`, `extraction_attempts`, `extractions` or `extracted_reports`
is refused by the database, not only by our code. This stops mistakes. Someone
with the database password could still switch the rule off or drop a table.

## 2026-12-30: Extraction stores danger, not urgency
One message can show how dangerous things are (0 to 3). Whether an incident is
urgent also depends on time and other messages, so the Week 5 rules decide it.

## 2026-12-30: Change tables with Alembic
Each table change is a numbered file in `db/migrations/versions/`, so every copy
of the database can be brought up to date the same way. The first change cannot
be undone, because that would delete the original messages.

## 2026-12-30: Follow the 8-week plan dated 27 December 2026
niranjan chose this PDF over the longer online plan. It means 50 incidents and
300 messages, React for the dashboard, and a week for verification. Rules from
the online plan that do not conflict with the PDF stay in `CLAUDE.md`.

## 2026-12-30: Set up the database and queue at the start
The build plan has this in Week 2. niranjan chose to include it in the first
setup. It covers PostgreSQL and Redis only; the API is added in Week 2.

## 2026-12-30: Build our own database image
The project needs PostGIS and pgvector in one database. `db/Dockerfile` starts
from the PostGIS image and copies in pgvector from its official image.

## 2026-12-30: Keep the locked test set outside the repository
The plan locks away 100 messages, with their incidents, for one final test in
Week 8. Keeping them elsewhere means they cannot influence the work before then. `.gitignore` also blocks
that folder in case it is created by accident.
