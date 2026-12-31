"""What the worker gets back when it asks for facts, and a source of saved answers.

An asker has a model, a prompt_version and ask(message, problem). It returns an
Answer. The one that calls Claude is in workers/claude.py.
"""

import json
from dataclasses import dataclass
from typing import Literal


@dataclass
class Answer:
    # replied: there is a full reply, which still has to be checked.
    # cut_short: the reply stopped early.      declined: Claude would not answer.
    # temporary_error: worth trying again.     setup_error: no message will work.
    kind: Literal["replied", "cut_short", "declined", "temporary_error", "setup_error"]
    raw_reply: str | None = None
    error: str | None = None
    retry_after: float = 0
    input_tokens: int | None = None
    output_tokens: int | None = None


class SavedReplies:
    """Answers from a file instead of Claude, so trying the system costs nothing."""

    model = "saved-replies"
    prompt_version = "none"

    def __init__(self, path):
        with open(path, encoding="utf-8") as file:
            self.learn(json.load(file))

    @classmethod
    def of(cls, messages):
        """The same, for messages that are already loaded. Some may have no reply."""
        replies = cls.__new__(cls)
        replies.learn(messages)
        return replies

    def learn(self, messages):
        self.replies = {m["text"]: m["reply"] for m in messages if "reply" in m}

    def ask(self, message, problem=None):
        if message not in self.replies:
            return Answer("declined", error="There is no saved reply for this message")
        return Answer("replied", json.dumps(self.replies[message], ensure_ascii=False))
