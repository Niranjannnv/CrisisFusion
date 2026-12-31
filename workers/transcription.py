"""The voice worker: writes a first draft of what each recording says.

It runs on this computer with a free, open model, and calls no paid service.
Install its packages and download the model (1.5 GB) once:
    python -m pip install -r requirements-voice.txt
    python -m workers.transcription --download
Then start it:
    python -m workers.transcription

The draft is often wrong about names and numbers, so it is only shown to a
person. Facts are taken from what that person writes down, never from the draft.
"""

import argparse
import io
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

from common import recordings

log = logging.getLogger("transcription")

MODEL = "adalat-ai/ct2-whisper-medium-ml-rmft"
MODEL_VERSION = "c57a16c07730e26918d2176c08d92bf62c7148c6"
LONGEST = 180  # seconds of sound
SOUND_RATE = 16_000  # what Whisper models expect
MAX_TRIES = 3
RETRY_WAIT = 30  # seconds
GIVE_UP_ON_WORKER = 1200  # a worker that is not done by now is treated as stopped
LOOK_AGAIN = 2  # seconds to wait when there is nothing to do


class CannotHear(Exception):
    """Trying again will not help. The text says why."""


@dataclass
class Heard:
    text: str
    warning: str | None = None


def read_sound(sound):
    """Turn a recording into the plain list of sound levels that the model needs."""
    import av
    import numpy

    parts, length = [], 0
    try:
        with av.open(io.BytesIO(sound)) as file:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=SOUND_RATE)
            for frame in file.decode(audio=0):
                for part in resampler.resample(frame):
                    parts.append(part.to_ndarray().reshape(-1))
                    length += len(parts[-1])
                # Stop here, so a small file cannot unpack into hours of sound.
                if length > LONGEST * SOUND_RATE:
                    raise CannotHear(f"The recording is longer than {LONGEST // 60} minutes.")
            for part in resampler.resample(None):
                parts.append(part.to_ndarray().reshape(-1))
    except (av.error.FFmpegError, IndexError):
        raise CannotHear("The recording could not be opened as sound.") from None
    if not parts:
        raise CannotHear("The recording is empty.")
    return numpy.concatenate(parts).astype("float32") / 32768


class Whisper:
    """The speech model. hear() returns a draft of the words."""

    model = f"{MODEL}@{MODEL_VERSION[:8]}"

    def __init__(self, download=False):
        # Without the download option, never go online.
        os.environ["HF_HUB_OFFLINE"] = "0" if download else "1"
        from faster_whisper import WhisperModel

        self.whisper = WhisperModel(
            MODEL, revision=MODEL_VERSION, device="cpu", compute_type="int8"
        )

    def hear(self, sound):
        # Temperature 0 means the same recording always gives the same draft.
        segments, _ = self.whisper.transcribe(
            read_sound(sound),
            language="ml",
            beam_size=1,
            temperature=0,
            condition_on_previous_text=False,
            vad_filter=True,  # skips silence, where the model tends to invent words
        )
        segments = list(segments)
        unsure = any(s.avg_logprob < -1 or s.compression_ratio > 2.4 for s in segments)
        return Heard(
            " ".join(s.text.strip() for s in segments).strip(),
            "The model was unsure or repeated itself." if unsure else None,
        )


class TranscriptionWorker:
    def __init__(self, pool, listener):
        self.pool = pool
        self.listener = listener

    def run_once(self):
        """Handle one recording. Returns what happened, or None if none is waiting."""
        with self.pool.connection() as db:
            job = db.execute(
                """
                UPDATE transcription_jobs j
                SET status = 'working', tries = tries + 1,
                    next_try_at = now() + make_interval(secs => %s)
                FROM messages m
                WHERE m.id = j.message_id AND j.message_id = (
                    SELECT message_id FROM transcription_jobs
                    WHERE status IN ('waiting', 'working') AND next_try_at <= now()
                    ORDER BY next_try_at LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING m.id, m.audio_path, j.tries
                """,
                [GIVE_UP_ON_WORKER],
            ).fetchone()
        if job is None:
            return None
        id, name, tries = job
        if tries > MAX_TRIES:
            return self.finish(id, tries, problem="The model stopped every time it tried.")
        try:
            heard = self.listener.hear(recordings.load(name))
        except (recordings.Damaged, CannotHear) as problem:
            return self.finish(id, tries, problem=str(problem))
        except KeyboardInterrupt:
            self.wait(id, tries, 0)  # someone pressed Ctrl+C, so start here next time
            raise
        except Exception as error:
            log.exception("Message %s could not be written down", id)
            if tries < MAX_TRIES:
                return self.wait(id, tries, RETRY_WAIT)
            return self.finish(id, tries, problem=f"The model failed: {type(error).__name__}")
        if not heard.text:
            return self.finish(id, tries, problem="The model heard no words.")
        return self.finish(id, tries, heard=heard)

    def finish(self, id, tries, heard=None, problem=None):
        """Save the draft, if there is one, and ask a person to listen."""
        with self.pool.connection() as db:
            ours = db.execute(
                "UPDATE transcription_jobs SET status = 'done'"
                " WHERE message_id = %s AND status = 'working' AND tries = %s RETURNING 1",
                [id, tries],
            ).fetchone()
            if not ours:
                return "taken_over"
            if heard:
                db.execute(
                    "INSERT INTO transcripts (message_id, made_by, model, text, warning)"
                    " VALUES (%s, 'model', %s, %s, %s)",
                    [id, self.listener.model, heard.text, heard.warning],
                )
            db.execute(
                "INSERT INTO review_items (message_id, reason, details) VALUES (%s, %s, %s)"
                " ON CONFLICT (message_id) WHERE outcome IS NULL DO NOTHING",
                [id, "check_transcript" if heard else "no_transcript"]
                + [heard.warning if heard else problem],
            )
        log.info("Message %s: %s", id, problem or "draft saved, ready for a person to check")
        return "drafted" if heard else "no_draft"

    def wait(self, id, tries, seconds):
        with self.pool.connection() as db:
            db.execute(
                "UPDATE transcription_jobs SET status = 'waiting',"
                " next_try_at = now() + make_interval(secs => %s)"
                " WHERE message_id = %s AND status = 'working' AND tries = %s",
                [seconds, id, tries],
            )
        return "retry_later"

    def run(self):
        while True:
            try:
                result = self.run_once()
            except psycopg.OperationalError as error:
                log.error("The database is not available: %s", error)
                result = None
            if result is None:
                time.sleep(LOOK_AGAIN)


def main():
    parser = argparse.ArgumentParser(description="Draft the words of voice notes. Runs free.")
    parser.add_argument("--download", action="store_true", help="get the model (1.5 GB), then stop")
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("faster_whisper", "httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    try:
        listener = Whisper(options.download)
    except ImportError:
        parser.error("Install the packages first: python -m pip install -r requirements-voice.txt")
    except Exception as error:
        if options.download:
            raise
        log.debug("Loading the model failed", exc_info=error)
        parser.error("Download the model first: python -m workers.transcription --download")
    if options.download:
        log.info("The model is ready.")
        return
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        timeout=5,
        check=ConnectionPool.check_connection,
    ) as pool:
        log.info("Waiting for voice notes. Press Ctrl+C to stop.")
        try:
            TranscriptionWorker(pool, listener).run()
        except KeyboardInterrupt:
            log.info("Stopped.")


if __name__ == "__main__":
    main()
