"""Keeps voice recordings as files, exactly as they arrived.

A file is named after its own contents (a SHA-256 code), so a different recording
can never replace it, and a damaged file is noticed when it is read.
"""

import hashlib
import os
import uuid
from pathlib import Path

LARGEST = 10 * 1024 * 1024  # bytes
DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / "recordings"

# How each kind of sound file starts: (where, what, name ending, web type)
KINDS = [
    (0, b"OggS", "ogg", "audio/ogg"),  # WhatsApp voice notes
    (4, b"ftyp", "m4a", "audio/mp4"),  # iPhone and most Android recorders
    (8, b"WAVE", "wav", "audio/wav"),
    (0, b"ID3", "mp3", "audio/mpeg"),
    (0, b"\xff\xfb", "mp3", "audio/mpeg"),
    (0, b"\x1aE\xdf\xa3", "webm", "audio/webm"),  # recorded in a browser
]
WEB_TYPES = {ending: web_type for _, _, ending, web_type in KINDS}


class Damaged(Exception):
    """The file is missing, or is not what was saved. The text says which."""


def folder():
    return Path(os.environ.get("RECORDINGS_FOLDER") or DEFAULT_FOLDER)


def ending_for(sound):
    """The name ending for these bytes, or None if they are not a known sound file."""
    for start, mark, ending, _ in KINDS:
        if sound[start : start + len(mark)] == mark:
            return ending
    return None


def save(sound, ending):
    """Store the bytes and return the file's name. Saving the same bytes twice is fine."""
    name = f"{hashlib.sha256(sound).hexdigest()}.{ending}"
    try:
        load(name)
        return name
    except Damaged:
        pass
    folder().mkdir(parents=True, exist_ok=True)
    unfinished = folder() / f"{uuid.uuid4()}.part"
    try:
        with open(unfinished, "xb") as file:
            file.write(sound)
            file.flush()
            os.fsync(file.fileno())
        os.replace(unfinished, folder() / name)
    finally:
        unfinished.unlink(missing_ok=True)
    return name


def load(name):
    """The exact bytes that were saved under this name."""
    try:
        sound = (folder() / name).read_bytes()
    except FileNotFoundError:
        raise Damaged("The recording's file is missing.") from None
    if hashlib.sha256(sound).hexdigest() != Path(name).stem:
        raise Damaged("The recording's file was changed or damaged after it was saved.")
    return sound


def name_of(db, message_id):
    """The file name of a message's recording, or None if there is none."""
    row = db.execute("SELECT audio_path FROM messages WHERE id = %s", [message_id]).fetchone()
    return row and row[0]
