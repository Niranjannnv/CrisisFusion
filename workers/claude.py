"""Asks Claude for the facts in one message, and sorts what can go wrong."""

import hashlib
import math
import os
from pathlib import Path

import anthropic

from common.reply_format import Reply
from workers.answers import Answer

INSTRUCTIONS = (Path(__file__).parent / "instructions.md").read_text(encoding="utf-8")
REPLY_FORMAT = {"type": "json_schema", "schema": anthropic.transform_schema(Reply)}
EFFORTS = ("low", "medium", "high")
TIMEOUT = 30  # seconds

# Claude's thinking counts towards this limit as well as its reply.
MAX_TOKENS = 8000

# No message can succeed until someone fixes these. The two spending limits are
# checked before RateLimitError, because the library treats them as a kind of it.
SPENDING_LIMITS = (
    anthropic.EnforcedSpendLimitReachedError,
    anthropic.ContractSpendLimitReachedError,
)
TEMPORARY = (
    anthropic.RateLimitError,
    anthropic.InternalServerError,  # includes "overloaded"
    anthropic.RequestTimeoutError,
    anthropic.ConflictError,
    anthropic.APIConnectionError,  # includes our own time limit
    anthropic.APIResponseValidationError,
)


class ClaudeAsker:
    def __init__(self, api_key, model, effort="low", http_client=None):
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is empty. Add your key to .env")
        if effort not in EFFORTS:
            raise ValueError(f"EXTRACTION_EFFORT must be one of: {', '.join(EFFORTS)}")
        self.model = model
        self.effort = effort
        # Changes by itself whenever the instructions or the effort change.
        digest = hashlib.sha256(INSTRUCTIONS.encode()).hexdigest()[:8]
        self.prompt_version = f"{digest}-{effort}"
        # The worker counts tries itself, so the library must not retry.
        self.client = anthropic.Anthropic(
            api_key=api_key, max_retries=0, timeout=TIMEOUT, http_client=http_client
        )

    def ask(self, message, problem=None):
        content = [{"type": "text", "text": f"<flood_message>\n{message}\n</flood_message>"}]
        if problem:
            note = f"An earlier answer for this message failed these checks: {problem}"
            content.append({"type": "text", "text": note})
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=INSTRUCTIONS,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.effort, "format": REPLY_FORMAT},
            )
        except SPENDING_LIMITS as error:
            return Answer("setup_error", error=describe(error))
        except TEMPORARY as error:
            return Answer("temporary_error", error=describe(error), retry_after=wait_asked(error))
        except anthropic.APIStatusError as error:  # wrong key, no credit, bad request
            return Answer("setup_error", error=describe(error))
        return read_response(response)


def read_response(response):
    text = "".join(block.text for block in response.content if block.type == "text")
    answer = Answer(
        "replied",
        raw_reply=text or None,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )
    if response.stop_reason == "refusal":
        answer.kind = "declined"
        answer.error = "Claude declined to answer"
    elif response.stop_reason != "end_turn" or not text:
        answer.kind = "cut_short"
        answer.error = f"The reply is not complete (stop reason: {response.stop_reason})"
    return answer


def describe(error):
    return f"{type(error).__name__}: {error}"


def wait_asked(error):
    """Seconds the API asked us to wait, or 0 if it did not say."""
    response = getattr(error, "response", None)
    try:
        seconds = float(response.headers["retry-after"])
    except (AttributeError, KeyError, ValueError):
        return 0
    return seconds if math.isfinite(seconds) and seconds > 0 else 0


def from_settings(effort=None):
    """Build the asker from the values in .env."""
    return ClaudeAsker(
        os.environ.get("ANTHROPIC_API_KEY"),
        os.environ.get("EXTRACTION_MODEL") or "claude-haiku-5-5",
        effort or os.environ.get("EXTRACTION_EFFORT") or "low",
    )
