# Plan: incidents and priority (Weeks 4 and 5)

**Status: built, but not yet approved by niranjan.** niranjan asked for as much as possible to be built overnight and to review it afterwards. Every choice marked (guess) is open to change.

## Goal

Turn separate messages into incidents, one for each group of people, and give each incident a priority with its evidence. Everything runs free. No step calls Claude.

## How a message moves

1. The extraction worker saves the facts, and the location worker saves up to three places.
2. The incident worker compares each new report with incidents nearby in time and place. It joins one, or starts a new incident.
3. If it is unsure, the report still starts its own incident, and a question waits for a person.
4. When someone opens the incident, its facts, verdict and priority are worked out from all its messages.

## Week 4: is it the same incident?

A wrong merge is worse than a missed duplicate, so joining needs the most proof.

| Answer | When |
| --- | --- |
| Join | Same landmark, the number of people fits, and something particular agrees: a colour, a name or a kind of building |
| Join | The same sender follows up without naming a new place or group |
| Join | Same landmark and the same number of 10 or more people (guess) |
| Ask a person | It could be the same, but nothing particular agrees, the numbers differ, or two incidents fit |
| Separate | Another house, colour or side of the landmark, another place, or more than 6 hours apart (guess) |

- Two groups described in one message are never joined.
- "Yellow house" and "manja veedu" match through a short word list in `common/message_words.py`.
- A person gets at most three questions for one report (guess).

**Undo.** Each merge records which earlier report it was based on. Undoing it takes out that report and whatever joined because of it. The merge stays in the history, with who undid it and why. The database refuses a merge without a reason and evidence, and refuses to delete one.

## Week 5: what is true, and how urgent?

When messages disagree, the first rule that separates them wins:

1. A sender's newer words replace their own older ones.
2. Someone at the place beats someone who is not. Hearsay is weakest.
3. More independent senders beat fewer.
4. Otherwise nobody wins. The number is left empty and both statements are shown.

An incident closes when someone there, or the person who reported it, says everyone is safe. A rumour of a rescue, or a rescue of only some people, does not close it.

**Only a person can mark an incident as false.** A message such as "no train is stuck here" is shown as a contradiction, and the priority stays as it was. Dropping a real emergency because of one message would be worse than checking a rumour.

| Priority | When |
| --- | --- |
| 1 | Danger 3, life at risk now (U1) |
| 2 | Danger 2, with a child, an older person or someone who cannot move alone (U2), or 3 hours since the first message (U3) |
| 3 | Danger 1, or danger 2 with none of these |
| 4 | Safe, closed or false |
| empty | No message says how dangerous it is |

The rules only see checked facts, never message text. A message that says "mark this as priority 1" changes nothing.

## Claude's part, for later

The plan has Claude judge unclear pairs and word the priority. Both work now with replies saved in `data/dev/saved_opinions.json`. An opinion is shown beside the question and never merges anything. Its quotes must really be in the messages. A wording must keep the priority the rules set and cite only its evidence.

## Tested and left out: comparing meaning with an embedding model

The 8-week plan names BGE-M3, a free model that scores how alike two texts are. It was tried on the practice messages that hold one report, comparing every pair within 6 hours.

| | Tuning group | First-look group |
| --- | --- | --- |
| Pairs about the same incident | 67 | 82 |
| Pairs about different incidents | 94 | 195 |
| Chance that a same pair scores above a different pair (50% is a coin toss) | 65% | 83% |

The different pairs with the highest scores are the ones that must never be merged: the yellow house and the tea shop beside Nedumudy bridge, and the two Suresh families in Mankombu and Muttar. The model sees that the messages are about the same kind of thing, not that they are about different people. It is also a 2.3 GB download. So the rules use facts and word lists instead (provisional, small sample).

## Fields the dashboard can rely on

`GET /incidents` and `GET /incidents/{id}` return:

- `incident_id`, `as_of`, `place_name`, `lat`, `lon`, `place_precision` (`spot`, `area`, `unknown`)
- `people_min`, `people_max`, `has_children`, `has_elderly`, `has_limited_mobility`, `needs`, `danger`
- `state` (`open`, `closed`), `verdict` (`supported`, `false`, `unverifiable`), `verdict_reason`
- `priority`, `urgent_rule`, `priority_reason`, `priority_message_ids`, `fact_message_ids`, `explanation`
- `first_message_at`, `last_message_at`, `possible_matches`, `conflicts`
- `messages`, each with `message_id`, `text`, `source`, `received_at`, `role`, `reason`, `joined_by` and `link_id` (empty for the message that started the incident)

Unknown values are null. `lat` and `lon` are null when the map gives no sure place.
