"""Sends thousands of invented messages through the real API, queue and workers.

Replies are made up on this computer, so nothing is sent to Claude and it is free.
Docker must be running. The test starts its own database and queue, and removes
them at the end:
    python -m eval.load_test burst
    python -m eval.load_test steady --rate 20
    python -m eval.load_test stops --rate 40 --reply-seconds 0.05

"stops" also kills the workers, the API, the queue and the database on the way,
then checks that no message was lost or counted twice.
"""

import argparse
import json
import logging
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from statistics import quantiles

import httpx2
import psycopg
from psycopg_pool import ConnectionPool

from common import queue as job_queue
from workers.answers import Answer
from workers.extraction import GROUP, Worker

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"

API = "http://127.0.0.1:8001"
DATABASE = "postgresql://load:load@127.0.0.1:5433/load"
QUEUE = "redis://127.0.0.1:6380/0"
COMPOSE = [
    "docker", "compose", "--project-directory", str(ROOT), "-p", "crisisfusion-load",
    "-f", str(ROOT / "docker-compose.yml"), "-f", str(ROOT / "eval" / "load_test.yml"),
]  # fmt: skip

SENDERS = 16
STAY_DOWN = 10  # seconds a stopped service stays down
GIVE_UP_AFTER = 900  # seconds without any message finishing

# Without the key, not even a mistake in this file could make a paid call.
SETTINGS = {key: value for key, value in os.environ.items() if key != "ANTHROPIC_API_KEY"} | {
    "ANTHROPIC_API_KEY": "",
    "DATABASE_URL": DATABASE,
    "REDIS_URL": QUEUE,
    "POSTGRES_USER": "load",
    "POSTGRES_PASSWORD": "load",
    "POSTGRES_DB": "load",
}


# The messages and their made-up replies


def kind_of(number):
    """4 in every 100 messages go wrong in a known way."""
    return {1: "declined", 2: "always bad", 3: "bad once", 4: "busy once"}.get(
        number % 100, "ordinary"
    )


def people_in(number):
    return number % 9 + 1


def text_of(number):
    return f"Load test {number}: {people_in(number)} people are stuck near the old temple"


class MockClaude:
    """Answers from the message text, after a chosen wait."""

    model = "mock"
    prompt_version = "load-test"

    def __init__(self, seconds, notes):
        self.seconds = seconds
        self.notes = Path(notes)  # a folder that all workers share

    def first_time(self, number):
        """True once for each number, whichever worker asks and even after a crash."""
        try:
            (self.notes / str(number)).touch(exist_ok=False)
        except FileExistsError:
            return False
        return True

    def ask(self, message, problem=None):
        time.sleep(self.seconds)
        number = int(re.match(r"Load test (\d+):", message)[1])
        kind = kind_of(number)
        if kind == "declined":
            return Answer("declined", error="Mock: declined")
        if kind == "busy once" and self.first_time(number):
            return Answer("temporary_error", error="Mock: busy")
        if kind == "always bad" or (kind == "bad once" and problem is None):
            return Answer("replied", '{"reports": "none"}')
        count = people_in(number)
        report = {
            "people_min": count,
            "people_max": count,
            "has_children": None,
            "has_elderly": None,
            "has_limited_mobility": None,
            "place_words": ["near the old temple"],
            "needs": ["rescue"],
            "danger": 2,
            "danger_and_time_words": ["stuck"],
            "evidence": [
                {"part": "people_min", "quote": f"{count} people"},
                {"part": "people_max", "quote": f"{count} people"},
                {"part": "needs", "quote": "stuck"},
                {"part": "danger", "quote": "stuck"},
            ],
        }
        return Answer("replied", json.dumps({"reports": [report]}))


def run_worker(seconds, notes):
    with ConnectionPool(
        DATABASE, min_size=1, timeout=5, check=ConnectionPool.check_connection
    ) as pool:
        Worker(pool, job_queue.connect(QUEUE), MockClaude(seconds, notes)).run()


# Starting and stopping things


def compose(*command):
    done = subprocess.run([*COMPOSE, *command], env=SETTINGS, capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"docker compose {command[0]} failed:\n{done.stderr}")


class Processes:
    """The API and the workers, each a separate program as in real use."""

    def __init__(self, workers, reply_seconds, notes, log):
        self.log = log
        self.worker_command = [
            sys.executable, "-m", "eval.load_test", "worker",
            "--reply-seconds", str(reply_seconds), "--notes", notes,
        ]  # fmt: skip
        self.api = None
        self.start_api()
        self.workers = [self.start(self.worker_command) for _ in range(workers)]

    def start(self, command):
        return subprocess.Popen(command, cwd=ROOT, env=SETTINGS, stdout=self.log, stderr=self.log)

    def start_api(self):
        self.api = self.start(
            [sys.executable, "-m", "uvicorn", "--factory", "api.main:start",
             "--port", "8001", "--no-access-log"]
        )  # fmt: skip

    def wait_for_workers(self):
        """Without this, the first messages also wait for the workers to start."""
        queue = job_queue.connect(QUEUE)
        for _ in range(600):
            groups = queue.xinfo_groups(job_queue.STREAM) if queue.exists(job_queue.STREAM) else []
            if groups and groups[0]["consumers"] >= len(self.workers):
                return
            time.sleep(0.2)
        raise RuntimeError("The workers did not start")

    def wait_for_api(self):
        for _ in range(100):
            try:
                if httpx2.get(f"{API}/status").status_code == 200:
                    return
            except httpx2.TransportError:
                pass
            time.sleep(0.2)
        raise RuntimeError("The API did not start")

    def kill_workers(self, how_many):
        """Kill without warning, as in a power cut, and start replacements."""
        for i in range(how_many):
            self.workers[i].kill()
            self.workers[i].wait()
            self.workers[i] = self.start(self.worker_command)

    def kill_api(self):
        self.api.kill()
        self.api.wait()
        time.sleep(STAY_DOWN)
        self.start_api()

    def crashed(self):
        """Programs that ended by themselves, which should never happen."""
        return sum(process.poll() is not None for process in [self.api, *self.workers])

    def stop(self):
        for process in [self.api, *self.workers]:
            process.kill()
            process.wait()


def restart(service):
    compose("kill", service)
    time.sleep(STAY_DOWN)
    compose("up", "-d", "--wait", service)


# Sending


class Sender:
    """Sends like a careful source: it repeats a message until it is accepted."""

    def __init__(self, messages, rate, client):
        self.messages, self.rate, self.client = messages, rate, client
        self.answers = Counter()
        self.seconds = []
        self.ids = {}
        self.different_ids = 0
        self.began = time.monotonic()

    def send(self, number):
        if self.rate:
            time.sleep(max(0, self.began + number / self.rate - time.monotonic()))
        # 1 in 100 is sent twice on purpose, as when a reply gets lost.
        for _ in range(2 if number % 100 == 50 else 1):
            self.send_until_accepted(number)

    def send_until_accepted(self, number):
        message = {
            "message_id": f"L-{number}",
            "source": "sms",
            "text": text_of(number),
            "received_at": datetime.now(UTC).isoformat(),
        }
        while True:
            started = time.monotonic()
            try:
                response = self.client.post(f"{API}/messages", json=message)
            except httpx2.TransportError:
                self.answers["no answer"] += 1
            else:
                self.answers[response.status_code] += 1
                if response.status_code in (200, 202):
                    self.seconds.append(time.monotonic() - started)
                    id = response.json()["id"]
                    if self.ids.setdefault(number, id) != id:
                        self.different_ids += 1
                    return
                if response.status_code < 500:
                    raise RuntimeError(f"Message {number} was refused: {response.text}")
            time.sleep(0.5)

    def progress(self):
        return len(self.ids) / self.messages


# Checking


def find_problems(db, messages):
    """Compare every saved row with what was sent. An empty list means all is well."""
    problems = []

    def expect(what, query, wanted=0):
        found = db.execute(query).fetchone()[0]
        if found != wanted:
            problems.append(f"{what}: expected {wanted:,}, found {found:,}")

    saved = db.execute("SELECT id, external_id, body FROM messages").fetchall()
    copies = Counter(external_id for _, external_id, _ in saved)
    wanted = {f"L-{number}": text_of(number) for number in range(messages)}
    lost = wanted.keys() - copies.keys()
    if lost:
        problems.append(f"{len(lost)} messages were lost, such as {min(lost)}")
    if len(saved) != len(copies):
        problems.append(f"{len(saved) - len(copies)} messages were saved twice")
    changed = sum(wanted.get(external_id) != body for _, external_id, body in saved)
    if changed:
        problems.append(f"{changed} messages do not have the text that was sent")

    refused = ("declined", "always bad")
    in_review = sum(kind_of(number) in refused for number in range(messages))
    expect("messages with facts",
           "SELECT count(*) FROM extraction_jobs WHERE status = 'extracted'",
           messages - in_review)  # fmt: skip
    expect("messages in review",
           "SELECT count(*) FROM extraction_jobs WHERE status = 'in_review'", in_review)  # fmt: skip
    expect("messages not finished",
           "SELECT count(*) FROM extraction_jobs WHERE status IN ('waiting', 'working')")  # fmt: skip
    expect("sets of facts", "SELECT count(*) FROM extractions", messages - in_review)
    expect("reports", "SELECT count(*) FROM extracted_reports", messages - in_review)
    expect("review items", "SELECT count(*) FROM review_items", in_review)

    # Totals can agree by luck, so look at each message as well.
    rows = db.execute(
        """
        SELECT m.external_id, j.status,
               (SELECT count(*) FROM extractions e WHERE e.message_id = m.id),
               (SELECT array_agg(r.people_min) FROM extractions e
                JOIN extracted_reports r ON r.extraction_id = e.id WHERE e.message_id = m.id),
               (SELECT count(*) FROM review_items i WHERE i.message_id = m.id)
        FROM messages m LEFT JOIN extraction_jobs j ON j.message_id = m.id
        """
    ).fetchall()
    mixed_up = []
    for external_id, status, extractions, people, reviews in rows:
        number = int(external_id.removeprefix("L-"))
        if kind_of(number) in refused:
            right = (status, extractions, people, reviews) == ("in_review", 0, None, 1)
        else:
            right = (status, extractions, reviews) == ("extracted", 1, 0)
            right = right and people == [people_in(number)]
        if not right:
            mixed_up.append(external_id)
    if mixed_up:
        why = db.execute(
            "SELECT m.external_id, i.reason, i.details, (SELECT string_agg(outcome, ', '"
            " ORDER BY id) FROM extraction_attempts a WHERE a.message_id = m.id)"
            " FROM messages m LEFT JOIN review_items i ON i.message_id = m.id"
            " WHERE m.external_id = ANY(%s) ORDER BY m.id LIMIT 10",
            [mixed_up],
        ).fetchall()
        problems.append(f"{len(mixed_up)} messages have the wrong result, such as:")
        problems += [", ".join(map(str, row)) for row in why]
    return problems


def finished(db):
    return db.execute(
        "SELECT count(*) FROM extraction_jobs WHERE status IN ('extracted', 'in_review')"
    ).fetchone()[0]


def wait_until_done(messages):
    """Wait for every message to finish and the queue to be empty."""
    queue = job_queue.connect(QUEUE)
    last, since = None, time.monotonic()
    while time.monotonic() - since < GIVE_UP_AFTER:
        with psycopg.connect(DATABASE) as db:
            done = finished(db)
        left = queue.xlen(job_queue.STREAM)
        pending = queue.xpending(job_queue.STREAM, GROUP)["pending"]
        if done == messages and left == 0 and pending == 0:
            return True
        if (done, left, pending) != last:
            last, since = (done, left, pending), time.monotonic()
        time.sleep(1)
    return False


# The report


def spread_of(values, unit=1000, name="ms", decimals=0):
    cuts = quantiles(values, n=100, method="inclusive")
    named = {"half within": cuts[49], "95% within": cuts[94], "99% within": cuts[98]}
    named["slowest"] = max(values)
    return ", ".join(f"{label} {value * unit:,.{decimals}f} {name}" for label, value in named.items())


def write_report(options, sender, db, sending_seconds, events, problems):
    delays = [
        float(row[0])
        for row in db.execute(
            """
            SELECT extract(epoch FROM coalesce(e.created_at, r.created_at) - m.saved_at)
            FROM messages m
            LEFT JOIN extractions e ON e.message_id = m.id
            LEFT JOIN review_items r ON r.message_id = m.id
            WHERE coalesce(e.created_at, r.created_at) IS NOT NULL
            """
        )
    ]
    total = float(
        db.execute(
            """
            SELECT extract(epoch FROM greatest((SELECT max(created_at) FROM extractions),
                (SELECT max(created_at) FROM review_items)) - (SELECT min(saved_at) FROM messages))
            """
        ).fetchone()[0]
    )
    asked = db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0]
    needed = sum(
        1 if kind_of(number) in ("ordinary", "declined") else 2
        for number in range(options.messages)
    )
    pace = f"{options.rate:g} a second" if options.rate else "as fast as possible"
    lines = [
        f"# Load test: {options.run}",
        "",
        (f"Measured {datetime.now(UTC):%d %B %Y} on {platform.system()} with"
        f" {os.cpu_count()} processor cores, Python {platform.python_version()}. Another"
        " computer will give other numbers."),
        "",
        f"- Result: {'**FAILED**' if problems else 'nothing lost, nothing counted twice'}",
        f"- Messages: {options.messages:,}, sent {pace} by {SENDERS} senders",
        (f"- Workers: {options.workers}, with made-up replies that take"
        f" {options.reply_seconds:g} seconds. Claude was not called"),
        (f"- Sending took {sending_seconds:.0f} s"
        f" ({options.messages / sending_seconds:.0f} messages a second)"),
        (f"- Everything was finished {total:.0f} s after the first message"
        f" ({options.messages / total:.0f} a second)"),
        f"- Time for the API to accept a message: {spread_of(sender.seconds)}",
        f"- Time from saved to finished: {spread_of(delays, 1, "s", 2)}",
        f"- API answers: {', '.join(f'{k}: {v:,}' for k, v in sorted(sender.answers.items(), key=str))}",
        f"- Questions to the mock: {asked:,} recorded, {needed:,} expected",
        "",
    ]
    if problems:
        lines += ["## Problems", "", *(f"- {problem}" for problem in problems), ""]
    if events:
        lines += ["## What was stopped", "", *(f"- {event}" for event in events), ""]
    return "\n".join(lines)


# Running


def stops(processes):
    """What to stop, and after what share of the messages has been sent."""
    return [
        (0.10, "One worker killed", lambda: processes.kill_workers(1)),
        (0.25, f"Queue killed, down {STAY_DOWN} s", lambda: restart("redis")),
        (0.45, f"Database killed, down {STAY_DOWN} s", lambda: restart("db")),
        (0.65, f"API killed, down {STAY_DOWN} s", processes.kill_api),
        (0.85, "All workers killed at once",
         lambda: processes.kill_workers(len(processes.workers))),
    ]  # fmt: skip


def run_test(options, notes, log):
    processes = Processes(options.workers, options.reply_seconds, notes, log)
    events, problems = [], []
    try:
        processes.wait_for_api()
        processes.wait_for_workers()
        limits = httpx2.Limits(max_connections=SENDERS)
        with (
            httpx2.Client(timeout=30, limits=limits) as client,
            ThreadPoolExecutor(SENDERS) as pool,
        ):
            sender = Sender(options.messages, options.rate, client)
            sending = pool.map(sender.send, range(options.messages))
            for share, name, action in stops(processes) if options.run == "stops" else []:
                while sender.progress() < share:
                    time.sleep(0.05)
                crashed = processes.crashed()
                if crashed:
                    problems.append(f"{crashed} programs ended by themselves before: {name}")
                events.append(f"{name}, after {len(sender.ids):,} messages were accepted")
                print(events[-1], file=sys.stderr)
                action()
            list(sending)  # raises any error from a sender
        sending_seconds = time.monotonic() - sender.began
        print(f"All sent in {sending_seconds:.0f} s", file=sys.stderr)

        if not wait_until_done(options.messages):
            problems.append(f"nothing finished for {GIVE_UP_AFTER} s, so the test gave up")
        if processes.crashed():
            problems.append(f"{processes.crashed()} programs ended by themselves")
        if sender.different_ids:
            problems.append(f"{sender.different_ids} repeated messages got a new id")
        with psycopg.connect(DATABASE) as db:
            problems += find_problems(db, options.messages)
            return write_report(options, sender, db, sending_seconds, events, problems), problems
    finally:
        processes.stop()


def main():
    parser = argparse.ArgumentParser(description="Test the system with many free messages.")
    parser.add_argument("run", choices=["burst", "steady", "stops", "worker"])
    parser.add_argument("--messages", type=int, default=10_000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--rate", type=float, default=0, help="messages a second; 0 is no limit")
    parser.add_argument("--reply-seconds", type=float, default=0, help="time each reply takes")
    parser.add_argument("--notes", help=argparse.SUPPRESS)  # used between the test's programs
    options = parser.parse_args()

    if options.run == "worker":  # started by the test itself
        logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(process)d %(message)s")
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        return run_worker(options.reply_seconds, options.notes)
    if options.run == "steady" and not options.rate:
        parser.error("steady needs --rate")

    RESULTS.mkdir(exist_ok=True)
    try:
        compose("down", "-v")  # left over from a test that was interrupted
        compose("up", "-d", "--build", "--wait")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       cwd=ROOT, env=SETTINGS, check=True, capture_output=True)  # fmt: skip
        with (
            (RESULTS / "load-test.log").open("w", encoding="utf-8") as log,
            tempfile.TemporaryDirectory() as notes,
        ):
            report, problems = run_test(options, notes, log)
    finally:
        compose("down", "-v")
    (RESULTS / f"load-{options.run}.md").write_text(report, encoding="utf-8")
    print(report)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
