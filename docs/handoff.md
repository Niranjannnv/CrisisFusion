# Handoff: where the project stands

Written on 30 December 2026, for continuing in Claude Code on a computer. Read `CLAUDE.md` and `docs/decisions.md` too. Update this file whenever a step is finished.

**Next step: Week 3, step 5, the report. It needs the true places from step 2 first.**

## Rules that matter most now

- niranjan approves a plan before any code is written. The Week 3 plan below is approved, so step 3 can start with a short outline of the files and functions. Later weeks need their own approved plan first.
- Every step must run free: no paid API calls, keys or services. The accuracy test in `eval/README.md` calls Claude and costs money, so do not run it unless niranjan asks.
- The locked test set stays outside this repository and unread until Week 8. Do not look for it, open it or ask for examples from it. Its messages are numbered M-4001 to M-4100.
- One small feature for each pull request, with tests. Then explain it simply and ask two interview questions.
- niranjan is new to developer tools and uses Windows PowerShell, so give short commands to copy. `.venv\Scripts\python` works without switching `.venv` on.

## What is built

| Part | Where |
| --- | --- |
| Database (PostgreSQL, PostGIS, pgvector) and queue (Redis) | `docker-compose.yml`, `db/` |
| Message API and review list | `api/main.py` |
| Extraction worker, with free saved replies or real Claude calls | `workers/extraction.py`, `workers/answers.py`, `workers/claude.py` |
| Checks that refuse guessed facts | `common/reply_format.py` |
| Extraction accuracy report. Never run with Claude, so there is no score yet | `eval/extraction_accuracy.py` |
| 100 invented messages with checked facts, including place words | `data/dev/field_labels.jsonl` |
| Map download, map file and `places` table | `workers/map_data.py`, `data/map/` |
| Location worker, which saves the places for each report | `workers/location.py` |
| Incident worker, merges, undo and questions. Built overnight, not yet reviewed | `workers/incidents.py`, `workers/grouping.py`, `common/incidents.py` |
| Contradictions, verdict and priority. Built overnight, not yet reviewed | `common/verification.py`, `common/priority.py` |
| Incident pages in the API | `api/incidents.py` |
| Waiting messages on the dashboard. See, listen, answer, and two examples in the demo | `common/reviews.py`, `web/src/Waiting.jsx`, `web/src/Answer.jsx` |
| Practice incidents, with drafted answers nobody has checked | `data/dev/incident_practice.jsonl`, `data/dev/incident_answers.jsonl` |
| Free load and crash test for intake and extraction. In 10,000 messages, nothing was lost or counted twice | `eval/load_test.py`, `eval/results/load-*.md` |
| Online copy of the demo on GitHub Codespaces, for the practice flood with friends | `.devcontainer/`, `windows/launch.py` |
| Practice flood: play a file of made-up messages, by hand or with the real gaps, and save what happened | `planner/practice.py`, `web/src/Playback.jsx` |
| Voice notes: recording, draft by a free speech model, check by a person. Tested with computer voices only | `api/voice.py`, `workers/transcription.py`, `docs/voice-plan.md` |
| Place matcher. Tuned on practice messages only, no score yet | `workers/matcher.py`, `common/sounds.py`, `common/place_words.py` |

After changing `common/sounds.py` or `common/place_words.py`, run the `map_data load` line again, because it saves every name by its sound. Also raise `RULES_VERSION` in `workers/matcher.py`, so that new results are saved beside the old ones. To try the matcher: `.venv\Scripts\python -m workers.matcher "Nedumudy palathinte aduthulla veedu"`.

The 100 answers had one quick check, not a close reading. Say so beside any score.

To run everything, with Docker Desktop open:

```powershell
docker compose up -d --build --wait
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m workers.map_data load
.venv\Scripts\python -m pytest
```

## Week 3 plan: locations (approved 30 December 2026)

**Goal:** turn place words such as "Nedumudy palathinte aduthulla veedu" into up to three possible places, each with a confidence level and a reason. Week 3 is done when we can report how often the true place is among the top three.

| Step | What | Status |
| --- | --- | --- |
| 1 | Map download, map file, `places` table | Done |
| 2 | True places, checked by niranjan | Being checked on a page outside this repository |
| 3a | Sound spelling and word lists: `common/sounds.py`, `common/place_words.py` | Done |
| 3b | Matcher: candidates and confidence: `workers/matcher.py`, table `place_names` | Done |
| 4 | Worker that saves results for each message: `workers/location.py` | Done |
| 5 | Report with the top-three score: `eval/location_accuracy.py` | Command done. **Next:** the score, waiting for step 2 |

**Step 2 needs no work here.** When niranjan finishes the page, the answers arrive as a pull request that adds `data/dev/true_places.jsonl`. Do not fill in true places from the matcher's own output, because that would be marking its own homework.

### Step 3: the matcher

Fixed written rules, so the same words always give the same answer and each answer can be explained.

1. **Split the phrase** into a village (Edathua), a name (St George), a type (palli: a church or mosque) and a position word (ethire: opposite). One report can have several phrases.
2. **Turn every name into a sound spelling.** Malayalam and Hindi letters become English letters. Level out common variations: zh and y, oo and u, ee and i, double letters. "തകഴി", "Thakazhi" and "Thakazhy" should come out alike.
3. **Use a short word list** for types, such as palam/പാലം/पुल (bridge) and kshetram/ക്ഷേത്രം (temple), and for endings such as "-inte" and "-il".
4. **Use a short list of other spellings** that rules cannot catch. The map writes Mankombu as "Moncompu" and "Mancombu".
5. **Compare with every place on the map** using `pg_trgm`, a free text-matching add-on that comes with PostgreSQL.

niranjan, or a fluent reader, checks the Malayalam in both word lists.

Return at most three candidates. Each has a place, a circle for the likely area, a confidence level and a one-line reason.

| Confidence | Rule |
| --- | --- |
| High | Name, type and village all agree, and no other place fits nearly as well |
| Medium | Name and type agree, but the village is missing or another place fits almost as well |
| Low | Only part agrees, such as the right village but no matching landmark |

- Circles are 150 metres around a landmark and 2 km around a village. Both are guesses.
- Position words are kept in the reason and never move the point.
- No named place, such as "near the bridge", gives no candidates, marked "no named place". Never guess.
- A landmark that is missing from the map gives the village, at low confidence, and the reason says so.
- A place outside Alappuzha gives no candidates.

Things already seen in the map file:

- Some names hold several names separated by ";".
- One place can appear twice, once as a dot and once as a building. Two bridges are both "Kidangara Bridge". Repeats should not fill the top three.
- Shrines and counters inside a large temple are listed as temples of their own.
- Two different churches in Edathua are called St George, and two different jetties are called Kavalam.
- Only 13 of the 1,567 schools have a Malayalam name, so matching by sound matters.
- Muttar has no village point.

### Step 4: saving the results

Add two tables. `location_results` has one row for each group of people in a message. `location_candidates` has up to three rows for each result.

- Never change original messages or extracted facts.
- Never edit a result. Better rules save a new result with a new version number.
- Copy the place's name and position into the candidate, because `places` is updated when a newer map is loaded.
- A small worker looks for extracted facts with no location yet, and carries on after a restart.
- Message text is only compared with names, never followed as an instruction.

### Step 5: the report

Use the checked place words in `data/dev/field_labels.jsonl`, so this measures matching alone and needs no Claude.

- Tune only on messages marked `practice`. Messages marked `scoring` are for the final score. Do not change rules after looking at how they did.
- A candidate is right if it is within 300 metres of the true landmark (a guess). When the truth is only a village, the right village counts.
- Score each message on the place it names, even if a later message corrects it.
- Show counts beside percentages: true place in the top three, true place first, right village only, vague messages left empty, landmark missing from the map (counts as a miss), and results by language and confidence level.
- Write the limits beside the score: the sample is small, whoever built the matcher may have seen the scoring messages, and the place words had only a quick check.

Three invented messages in `data/dev/saved_replies.json` name real landmarks, to try the whole path from message to map.

## Label rules the matcher needs

- `place_words` are exact phrases copied from the message. Floors and rooms are left out unless they are the only place given.
- An incident's true place has a precision: `spot` (a building, landmark or junction), `area` (a village or ward) or `unknown`.
- Unknown values stay null. Coordinates are null if the messages do not reveal the place.
- Languages are `en`, `ml` (Malayalam), `ml-Latn` (Malayalam in English letters), `hi` (Hindi) and `mixed`.
- The landmarks are meant to be real public places. The people, houses and events are invented, so for "house behind the temple" the true point is the temple.

## Later weeks

From the 8-week plan. Each needs its own plan, approved by niranjan.

**Weeks 4 and 5 are built and wait for niranjan's review.** See `docs/incidents-plan.md` for the design, the guesses, and why the embedding model was tested and left out. Still to do: check the drafted incident answers, then measure again.

**Week 4: incident matching.** The hardest week. Narrow candidates by distance and time. Score similarity with embeddings (an open multilingual model such as BGE-M3), people count and needs. The plan asks Claude about borderline pairs only, which costs money, so send those to a person or use saved replies until niranjan decides. Merge, keep separate or send to a person. Store the reason and evidence for every merge, and make every merge reversible. Done when wrong merges and missed duplicates are both measured. A wrong merge is the worse error.

Label rules for Week 4: an incident is one group of people, in one place, during one emergency. Two messages belong together only if the place, the people and the time all fit. Time means within 6 hours of another message in the incident (a guess), or a clear reference to it. If you cannot tell, keep them separate and note the possible match. The practice part of the incident answer key is in `data/dev/`, still unchecked. The part for scoring stays outside until it is needed.

**Week 5: verification and priority.** Detect contradictions and newer updates. Set priority with written rules: danger level, mobility, children, elderly and waiting time. Explain each priority by citing message IDs. Test messages that try to give the model instructions. Done when every priority shows its evidence.

Draft rules, where danger runs from 0 (safe) to 3 (life at risk now). An incident is urgent if:

- U1: danger is 3; or
- U2: danger is 2 and the group has a child aged 12 or under, someone aged 60 or over, or someone who cannot move without help; or
- U3: danger is 2 and at least 3 hours have passed since the first message.

Priority is 4 if false, closed or danger 0; 1 for U1; 2 for U2 or U3; 3 for danger 1 or 2 that is not urgent; and null if danger is unknown. The ages and hours are guesses.

**Week 6: boat planning and dashboard.** Built before niranjan's review, and connected to the real incidents, priorities and saved approvals. `python -m planner.demo` runs the whole system in one window without paid calls. `docs/week6-plan.md` has the design, the guesses to check and what is still missing. No boat is ever sent without a person's approval.

**Week 7: voice, load and failures.** Voice notes are built, but no real person's voice has been tested; see `docs/voice-plan.md`. The 10,000-message and crash tests are done with made-up replies. Still to do: the small batch with the real API, which costs money, so ask first.

**Week 8: evaluation and presentation.** Run the locked test set once. Compare with a single-prompt Claude version (this also costs money, so ask first). Write the README, architecture diagram and limitations, and record a 3-minute demo. Done when another person can run the project from the instructions.

If time runs short, cut in this order: voice, route detail, dashboard polish. Keep extraction, matching and evaluation.
