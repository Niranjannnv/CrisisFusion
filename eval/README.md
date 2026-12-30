# Evaluation

Scoring scripts and results. Show counts beside percentages, such as "3 of 50".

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
