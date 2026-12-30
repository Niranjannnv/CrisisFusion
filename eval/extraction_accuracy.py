"""Asks Claude about development messages and reports how accurate each field is.

This costs money and needs ANTHROPIC_API_KEY in .env. Start small:
    python -m eval.extraction_accuracy practice --limit 5
    python -m eval.extraction_accuracy practice
    python -m eval.extraction_accuracy practice --effort medium
    python -m eval.extraction_accuracy scoring

Every answer is saved as it arrives, so running the same command again asks only
about messages that have no answer yet.
"""

import argparse
import json
import sys
import time
from collections import Counter
from itertools import permutations
from pathlib import Path

from dotenv import load_dotenv

from common.reply_format import SINGLE_PARTS, BadReply, read_reply, same_spelling
from workers import claude
from workers.extraction import MAX_TRIES, RETRY_WAITS

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data" / "dev" / "field_labels.jsonl"
RESULTS = ROOT / "eval" / "results"

PHRASES = ("place_words", "danger_and_time_words")
FIELDS = (*SINGLE_PARTS, "needs", *PHRASES)
GRADES = ("correct", "correctly empty", "missed", "wrong", "invented")

# US dollars per million input and output tokens, checked on 30 December 2026.
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}


class Stopped(Exception):
    """Claude cannot be asked right now. Answers so far are kept."""


# Asking


def ask_like_the_worker(asker, text, sleep=time.sleep):
    """One message with the worker's rules: a bad reply gets one more try."""
    result = {"outcome": "in_review", "error": None, "input_tokens": 0, "output_tokens": 0}
    problem, tries = None, 0
    while True:
        tries += 1
        answer = asker.ask(text, problem)
        result["input_tokens"] += answer.input_tokens or 0
        result["output_tokens"] += answer.output_tokens or 0
        result["raw_reply"], result["error"] = answer.raw_reply, answer.error
        if answer.kind == "setup_error":
            raise Stopped(answer.error)
        if answer.kind == "temporary_error":
            if tries >= MAX_TRIES:
                raise Stopped(answer.error)
            sleep(max(RETRY_WAITS[tries - 1], answer.retry_after))
            continue
        if answer.kind == "declined":
            return result
        if answer.kind == "replied":
            try:
                read_reply(answer.raw_reply, text)
                return result | {"outcome": "ok", "error": None}
            except BadReply as bad:
                result["error"] = str(bad)
        if problem is not None or tries >= MAX_TRIES:
            return result
        problem = result["error"]


def read_lines(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def spread(rows, limit):
    """Pick rows from the whole list, not only its start."""
    if not limit or limit >= len(rows):
        return rows
    return [rows[i * len(rows) // limit] for i in range(limit)]


def collect(asker, rows, path):
    """Ask about every row that has no saved answer yet."""
    done = {answer["message_id"] for answer in read_lines(path)}
    path.parent.mkdir(exist_ok=True)
    for row in rows:
        if row["message_id"] in done:
            continue
        result = ask_like_the_worker(asker, row["text"])
        with path.open("a", encoding="utf-8") as file:
            line = {"message_id": row["message_id"], **result}
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
        print(row["message_id"], result["outcome"], file=sys.stderr)


# Scoring


def same_phrase(text):
    return same_spelling(text).casefold().strip(" .,!?;:।'\"")


def grade_single(label, found):
    if label is None:
        return "correctly empty" if found is None else "invented"
    if found is None:
        return "missed"
    return "correct" if label == found else "wrong"


def grade_list(labels, found, phrases):
    """Grade each item. Yields (grade, labelled item, found item)."""
    if not labels and not found:
        yield "correctly empty", None, None
        return
    key = same_phrase if phrases else str
    labels, found = list(labels), list(found)

    def pairs(match, grade):
        for label in list(labels):
            other = next((item for item in found if match(key(label), key(item))), None)
            if other is not None:
                labels.remove(label)
                found.remove(other)
                yield grade, label, other

    yield from pairs(lambda a, b: a == b, "correct")
    if phrases:  # the same words, but starting or stopping in another place
        yield from pairs(lambda a, b: a in b or b in a, "wrong")
    yield from (("missed", label, None) for label in labels)
    yield from (("invented", None, item) for item in found)


def grade_report(label, found):
    """Yields (field, grade, labelled value, found value)."""
    for field in SINGLE_PARTS:
        yield field, grade_single(label[field], found[field]), label[field], found[field]
    for field in ("needs", *PHRASES):
        for grade, *values in grade_list(label[field], found[field], field in PHRASES):
            yield field, grade, *values


def grade_message(labels, found):
    """Grade reports in the order that agrees best. Needs equal numbers of reports."""

    def mistakes(grades):
        return sum(grade not in ("correct", "correctly empty") for _, grade, *_ in grades)

    options = (
        [grade for pair in zip(labels, order) for grade in grade_report(*pair)]
        for order in permutations(found)
    )
    return min(options, key=mistakes)


# The report


def share(part, whole):
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "none"


def table(headings, rows):
    def line(cells):
        text = (str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells)
        return "| " + " | ".join(text) + " |"

    return "\n".join([line(headings), line(["---"] * len(headings)), *map(line, rows)])


def write_report(part, rows, answers, model, prompt_version):
    answers = {answer["message_id"]: answer for answer in answers}
    asked = [row for row in rows if row["message_id"] in answers]
    totals = {field: Counter() for field in FIELDS}
    languages = {}
    differences, other_count, in_review = [], [], []
    scored = 0

    for row in asked:
        answer = answers[row["message_id"]]
        if answer["outcome"] != "ok":
            in_review.append([row["message_id"], answer["error"], row["text"]])
            continue
        reply = read_reply(answer["raw_reply"], row["text"])
        found = [report.model_dump() for report in reply.reports]
        if len(found) != len(row["reports"]):
            other_count.append([row["message_id"], len(row["reports"]), len(found), row["text"]])
            continue
        scored += 1
        by_language = languages.setdefault(row["language"], {f: Counter() for f in FIELDS})
        for field, grade, label, value in grade_message(row["reports"], found):
            totals[field][grade] += 1
            by_language[field][grade] += 1
            if grade not in ("correct", "correctly empty"):
                differences.append([grade, row["message_id"], field, label, value, row["text"]])

    def right(counts):
        return share(counts["correct"] + counts["correctly empty"], counts.total())

    unchecked = sum(not row["checked_by"] for row in asked)
    tokens_in = sum(answer["input_tokens"] for answer in answers.values())
    tokens_out = sum(answer["output_tokens"] for answer in answers.values())
    lines = [
        f"# Extraction accuracy: {part} messages",
        f"Model {model}, instructions {prompt_version}. Asked {len(asked)} of {len(rows)}.",
    ]
    if unchecked:
        lines.append(
            f"**Not a real score yet: {unchecked} of {len(asked)} correct answers are"
            " drafts by Claude that no person has checked.**"
        )
    if part == "practice":
        lines.append("Practice messages are used to improve the instructions, so expect"
                     " these scores to be better than on new messages.")  # fmt: skip
    lines += [
        f"- Scored below: {share(scored, len(asked))}",
        f"- Sent to review: {share(len(in_review), len(asked))}",
        f"- Different number of reports, not scored: {share(len(other_count), len(asked))}",
        f"- Tokens: {tokens_in:,} in, {tokens_out:,} out",
    ]
    if model in PRICES and answers:
        price_in, price_out = PRICES[model]
        cost = (tokens_in * price_in + tokens_out * price_out) / 1_000_000
        lines.append(f"- Cost: ${cost:.4f}, or ${cost / len(answers) * 300:.2f} for 300 messages")

    lines += ["## Each field", table(
        ["Field", "Right", *(grade.capitalize() for grade in GRADES)],
        [[f, right(totals[f]), *(totals[f][grade] for grade in GRADES)] for f in FIELDS],
    )]  # fmt: skip
    lines.append(
        "Right is correct plus correctly empty. Needs and phrases are counted one item"
        " at a time. A phrase is wrong when it overlaps the labelled phrase but starts"
        " or stops in another place, and invented when it is copied from the message"
        " but was not labelled."
    )
    names = sorted(languages)
    lines += ["## Right answers by language", table(
        ["Field", *names],
        [[f, *(right(languages[name][f]) for name in names)] for f in FIELDS],
    )]  # fmt: skip

    headings = ["Message", "Field", "Label", "Claude", "Text"]
    for grade in ("invented", "wrong", "missed"):
        found = [row[1:] for row in differences if row[0] == grade]
        lines += [f"## Every {grade} value", table(headings, found) if found else "None."]
    if other_count:
        lines += ["## Different number of reports",
                  table(["Message", "Label", "Claude", "Text"], other_count)]  # fmt: skip
    if in_review:
        lines += ["## Sent to review", table(["Message", "Why", "Text"], in_review)]
    # Keep list items together, and put a blank line between everything else.
    text = "\n\n".join(lines) + "\n"
    return text.replace("\n\n- ", "\n- ").replace("\n- Scored", "\n\n- Scored", 1)


def main():
    parser = argparse.ArgumentParser(description="Measure extraction accuracy per field.")
    parser.add_argument("part", choices=["practice", "scoring"])
    parser.add_argument("--limit", type=int, help="ask about only this many messages")
    parser.add_argument("--effort", choices=claude.EFFORTS, help="default: the value in .env")
    options = parser.parse_args()

    # Windows terminals may not expect Malayalam and Hindi letters.
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    try:
        asker = claude.from_settings(options.effort)
    except ValueError as error:
        parser.error(str(error))
    rows = [row for row in read_lines(LABELS) if row["part"] == options.part]
    name = f"extraction-{options.part}-{asker.model}-{asker.prompt_version}"
    path = RESULTS / f"{name}.jsonl"
    try:
        collect(asker, spread(rows, options.limit), path)
    except Stopped as stopped:
        parser.exit(1, f"Stopped: {stopped}\nRun the same command again to carry on.\n")
    report = write_report(
        options.part, rows, read_lines(path), asker.model, asker.prompt_version
    )
    path.with_suffix(".md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
