# Workers

Background jobs: extraction (Week 2), location (Week 3), matching (Week 4), verification (Week 5) and speech to text (Week 7).

- `extraction.py` takes messages from the queue, retries, and saves the result.
- `../common/reply_format.py` holds the fixed JSON format and the checks for guessed values.
- `answers.py` supplies saved replies. The part that calls Claude comes next.
- `map_data.py` downloads the free district map and loads it into the database. See `../data/map/README.md`.
