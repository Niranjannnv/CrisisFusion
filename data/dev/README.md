# Development data

Development messages and their labels. Invented messages only, never real victims' data. The target is 50 incidents and 300 messages in total, with 100 of those messages locked away as the final test set.

The locked test set does not belong here or anywhere else in this repository. Keep it outside until Week 8.

`field_labels.jsonl` holds 100 messages with the facts each one states, for measuring extraction. 40 are for practice and 60 for scoring. `checked_by` names who checked that answer (all 100 had one quick check, see `docs/decisions.md`), and `unsure` says where the draft was a close call.

`saved_replies.json` holds invented messages with example replies, for trying the extraction worker without Claude. Three of them name real landmarks, to try the location worker too.

`incident_practice.jsonl` holds 90 practice messages with their facts and the incident each belongs to. 40 (`tuning`) are the practice messages above. The other 50 (`first_look`) have facts drafted by Claude that nobody has checked. `incident_answers.jsonl` holds the drafted final picture of those 17 incidents, also unchecked.

`saved_opinions.json` holds example opinions on unclear pairs and priorities, for trying `python -m workers.advice --saved-replies data/dev/saved_opinions.json` without Claude.

`demo_day.json` holds 14 invented messages with prepared replies, for `python -m planner.demo`. The reply for R-01 is wrong on purpose. They were written to show the system working, so never use them for a score.

`demo_voice_note.ogg` is the voice note V-01 in the demo. A computer voice reads an invented message: Piper "ml_IN google medium", trained on the Malayalam recordings of [OpenSLR 63](https://openslr.org/63/) by Google. The voice's own card gives the licence as [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Phone-like noise was added. The draft beside it in `demo_day.json` is what the speech model really wrote.
