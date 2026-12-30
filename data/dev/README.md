# Development data

Development messages and their labels. Invented messages only, never real victims' data. The target is 50 incidents and 300 messages in total, with 100 of those messages locked away as the final test set.

The locked test set does not belong here or anywhere else in this repository. Keep it outside until Week 8.

`field_labels.jsonl` holds 100 messages with the facts each one states, for measuring extraction. 40 are for practice and 60 for scoring. `checked_by` names who checked that answer (all 100 had one quick check, see `docs/decisions.md`), and `unsure` says where the draft was a close call.

`saved_replies.json` holds invented messages with example replies, for trying the extraction worker without Claude. Three of them name real landmarks, to try the location worker too.
