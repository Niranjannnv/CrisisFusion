# Voice notes (Week 7)

**Status: built, and merged by niranjan on 31 December 2026.** Every choice marked (guess) can still change.

**Goal:** take a Malayalam recording as a flood report. Everything runs free, on one computer.

## How a voice note moves

1. `POST /voice-notes` saves the recording exactly as it arrived. The file is named after its own contents, so another recording can never replace it, and a damaged file is noticed.
2. The voice worker (`workers/transcription.py`) writes a draft of the words, using a free model on this computer.
3. The note goes to the review list, with the draft and a link to the recording. A person listens, corrects the draft and sends what they hear. If the model fails, the note goes there without a draft.
4. Only the person's words go on to extraction, places and incidents, the same way as a typed message.

The recording, the draft and the person's version are all kept, and none can be edited.

## Why a person checks every note

The drafts read well but change facts. In the small test below, "two children and grandmother are here" (ഉണ്ട്) ended in "one" (ഒന്ന്), "no boat needed" became "no vote needed", and "the medicine has run out" became a word that does not make sense. Place names came out wrong too: കാവാലം as കാവാലും, മുട്ടാർ as മുറ്റാർ. A wrong place could send a boat the wrong way, and the rule here is never to guess.

**The price is time:** an urgent voice note waits until someone listens. Letting drafts through automatically would be faster and riskier. This is niranjan's choice.

## Which model

The plan asks to compare Whisper with an AI4Bharat model. Three openly downloadable Malayalam versions of Whisper were compared on 12 invented messages, read by two computer voices and then made to sound like a phone call: narrow sound, background noise and strong compression.

| Model | Download | Letter errors, voice 1 | Letter errors, voice 2 | Word errors, voice 1 | Word errors, voice 2 |
| --- | --- | --- | --- | --- | --- |
| `adalat-ai/ct2-whisper-medium-ml-rmft` (chosen) | 1.5 GB | 3.8% | 4.8% | 21% | 28% |
| `rontroy/whisper-large-v3-malayalam-ct2` | 3.1 GB | 8.8% | 7.9% | 37% | 30% |
| `vrclc/Whisper-small-Malayalam` | 1.0 GB | 13.3% | 8.4% | 57% | 34% |

Word errors look high partly because Malayalam words can be written joined or apart (അഞ്ച് പേർ, അഞ്ചുപേർ), which counts as a mistake. Letter errors are the fairer number.

**Chosen:** [adalat-ai/ct2-whisper-medium-ml-rmft](https://huggingface.co/adalat-ai/ct2-whisper-medium-ml-rmft), Apache 2.0 licence, 1.5 GB. It had the fewest letter errors on both voices.

**AI4Bharat was not run here.** Its newer model, IndicConformer, can only be downloaded after signing in to Hugging Face. For its older IndicWhisper, the makers of the chosen model [published a comparison](https://huggingface.co/adalat-ai/ct2-whisper-medium-ml-rmft): 39.6% word errors for the chosen model and 48.0% for IndicWhisper overall, and 46.1% and 65.7% on everyday speech. Those are the makers' own numbers.

**What this test does not show:** how well it hears real people. Computer voices are clearer than a frightened person beside running water, and the models may have been trained on recordings of the same speakers. Expect worse. The next step is a few invented messages recorded by volunteers.

## Choices and limits

- Recordings can be OGG (WhatsApp), M4A, MP3, WAV or WebM, up to 10 MB and 3 minutes (guess). A longer one is kept, and a person listens to it.
- On this test computer (4 processor cores) a draft took 1.5 to 2.5 times as long as the recording.
- The model always listens for Malayalam. Hindi or English notes will get a poor draft.
- After 3 failed tries a person gets the note without a draft.
- A person's version is final, because facts are taken from it once.
- The dashboard plays waiting voice notes and takes the answer. It wants the note played to the end first, but only the page checks this, not the API. The demo has one voice note, with a draft that the model wrote earlier.
- Recordings are in the `recordings` folder, which is never uploaded to GitHub. A backup needs that folder as well as the database.

## New pieces to install

| What | Why | Size |
| --- | --- | --- |
| `python-multipart` in `requirements.txt` | Lets the API receive files | Tiny |
| `faster-whisper` and `av` in `requirements-voice.txt` | Run the model and open sound files. Only the voice worker needs them | About 350 MB |
| The speech model | Downloaded once with `--download` | 1.5 GB |

"Start demo" installs only the first one.
