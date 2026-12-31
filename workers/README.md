# Workers

Background jobs: extraction (Week 2), location (Week 3), matching (Week 4), verification (Week 5) and speech to text (Week 7).

- `transcription.py` drafts the words of voice notes with a free model on this computer. A person checks every draft.
- `extraction.py` takes messages from the queue, retries, and saves the result.
- `../common/reply_format.py` holds the fixed JSON format and the checks for guessed values.
- `answers.py` supplies saved replies. The part that calls Claude comes next.
- `matcher.py` turns place words into up to three places on the map, with a confidence level and a reason.
- `location.py` runs the matcher on every saved report and stores the places.
- `map_data.py` downloads the free district map and loads it into the database. See `../data/map/README.md`.
- `grouping.py` holds the rules for "is this the same incident?". It saves nothing.
- `incidents.py` runs those rules on every located report, and saves merges and questions.
- `advice.py` adds saved example opinions to questions and priorities. It decides nothing.
