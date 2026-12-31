"""Voice note routes: save a recording, and listen to it."""

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import AwareDatetime, Field

from api.text import Text
from common import recordings

router = APIRouter()


@router.post("/voice-notes", status_code=202)
def save_voice_note(
    request: Request,
    response: Response,
    recording: Annotated[UploadFile, File()],
    message_id: Annotated[Text, Form()],
    received_at: Annotated[AwareDatetime, Form()],
    sender_id: Annotated[Text | None, Form()] = None,
    language: Annotated[Literal["en", "ml", "ml-Latn", "hi", "mixed"] | None, Form()] = None,
):
    """Save a recording. A model drafts its words, then a person checks them."""
    sound = recording.file.read(recordings.LARGEST + 1)
    if len(sound) > recordings.LARGEST:
        raise HTTPException(413, "The recording is larger than 10 MB.")
    ending = recordings.ending_for(sound)
    if ending is None:
        raise HTTPException(415, "This is not an OGG, M4A, MP3, WAV or WebM recording.")
    # The file comes first, so a saved message always has its recording.
    name = recordings.save(sound, ending)

    with request.app.state.pool.connection() as db, db.transaction():
        row = db.execute(
            """
            INSERT INTO messages
                (source, external_id, sender_id, language, audio_path, received_at)
            VALUES ('voice_note', %s, %s, %s, %s, %s)
            ON CONFLICT (source, external_id) DO NOTHING RETURNING id
            """,
            [message_id, sender_id, language, name, received_at],
        ).fetchone()
        if row:
            db.execute("INSERT INTO transcription_jobs (message_id) VALUES (%s)", row)
            return {"id": row[0]}
        id, first_name = db.execute(
            "SELECT id, audio_path FROM messages WHERE source = 'voice_note' AND external_id = %s",
            [message_id],
        ).fetchone()
    if first_name != name:
        raise HTTPException(409, "A different voice note already has this message_id.")
    response.status_code = 200
    return {"id": id}


@router.get("/messages/{id}/recording")
def play_recording(request: Request, id: Annotated[int, Field(ge=1, lt=2**63)]):
    """The original recording, exactly as it arrived."""
    with request.app.state.pool.connection() as db:
        return recording_reply(recordings.name_of(db, id))


def recording_reply(name):
    """The sound file with this name, for a browser. The dashboard uses this too."""
    if not name:
        raise HTTPException(404, "There is no recording with this id.")
    try:
        sound = recordings.load(name)
    except recordings.Damaged as problem:
        raise HTTPException(500, str(problem)) from None
    web_type = recordings.WEB_TYPES[name.rsplit(".", 1)[-1]]
    return Response(sound, media_type=web_type, headers={"X-Content-Type-Options": "nosniff"})
