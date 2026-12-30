# Common

Code used by both the API and the workers, such as the message queue.

- `sounds.py` rewrites a name by its sound, so spellings in English, Malayalam and Hindi letters can be compared.
- `place_words.py` holds the word lists: kinds of places, position words, and names with very different spellings.
- `message_words.py` holds word lists for comparing messages: colours, buildings, and phrases such as "I heard".
- `report.py` reads one group of people from one message, with its possible places.
- `incidents.py` saves merges and undos.
- `verification.py` settles facts that disagree. `priority.py` holds the priority rules.
- `pictures.py` builds the full picture of an incident for the API.
- `advice.py` checks a model's opinion before it is saved.
