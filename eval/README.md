# Evaluation

Scoring scripts and results. Show counts beside percentages, such as "3 of 50".

## Location accuracy

Free: it never calls Claude. It needs the map in the database and
`data/dev/true_places.jsonl`, and gives no score until a person has confirmed
every place there.

1. `python -m eval.location_accuracy practice`
2. `python -m eval.location_accuracy scoring`, once the rules are finished

`true_places.jsonl` has one line for each group of people with place words:
`message_id`, `report` (1 for the first group), `kind`, `name`, `osm_id`, `lat`,
`lon`, `village_osm_id` and `checked_by`. Unknown values are null.

| Kind | Meaning |
| --- | --- |
| `landmark` | A place on our map. Within 300 metres counts as right |
| `village` | The message names only a village. The same village counts as right |
| `missing` | A real landmark that is not on our map. Always a miss |
| `none` | No place is named. Right only if the matcher finds nothing |
| `unsure` | The person could not tell. Not scored |

## Incidents and priority

Both run free, and keep nothing in the database:

- `python -m eval.incident_matching` counts wrong merges and missed duplicates.
- `python -m eval.priority_check` counts urgent incidents that were missed.

They use practice messages with drafted answers that nobody has checked, so the
results are provisional. The rules were adjusted on the `tuning` group. The
`first_look` group was run afterwards, and only a spelling fix and the limit of
three questions came later. Whoever wrote the rules had read both groups.

## Extraction accuracy

Needs `ANTHROPIC_API_KEY` in `.env` and costs money. From the main folder, with
`.venv` switched on, run these in order and read each report before the next:

1. `python -m eval.extraction_accuracy practice --limit 5`
2. `python -m eval.extraction_accuracy practice`
3. `python -m eval.extraction_accuracy practice --effort medium`
4. `python -m eval.extraction_accuracy scoring`, adding `--effort medium` if that
   did better

Reports and Claude's raw answers are saved in `results/`. Running a command again
asks only about messages that have no answer yet, so a stopped run can carry on.
Changing the instructions starts a new set of results.

| Result | Meaning |
| --- | --- |
| Correct | Same as the checked answer |
| Correctly empty | The message does not say, and Claude left it empty |
| Missed | The message says, and Claude left it empty |
| Wrong | Both have a value, but they differ |
| Invented | The message does not say, and Claude filled it in |

Do not change the instructions after looking at the scoring messages. That would
turn them into practice messages. Until a person has checked the answers in
`data/dev/field_labels.jsonl`, the report says it is not a real score.

## Load and crash test

Free: replies are made up on your computer and Claude is never called. Docker must
be running. The test uses its own database and queue, and removes them at the end,
so your saved messages are safe.

| Command | What it does |
| --- | --- |
| `python -m eval.load_test burst` | Sends 10,000 messages as fast as possible |
| `python -m eval.load_test steady --rate 20 --reply-seconds 2 --workers 50` | Sends 20 a second, with replies that take 2 seconds |
| `python -m eval.load_test stops --rate 40 --reply-seconds 0.05` | Also kills workers, queue, database and API on the way |

Add `--messages 500` for a quick try. Each report is saved in `results/` and says
at the top whether anything was lost or counted twice. The numbers belong to the
computer it ran on. "Slowest" is long after a kill on purpose: a killed worker's
message is taken over after about 3 minutes.
