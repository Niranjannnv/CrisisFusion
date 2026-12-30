"""Puts saved messages on the Redis queue for extraction.

The database is the record of what still needs doing. The queue only carries
message IDs, so if it is down or loses one, the message is queued again later.
"""

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

STREAM = "extraction"
QUEUE_AGAIN_AFTER = "10 minutes"


def connect(redis_url):
    # Give up quickly, so a queue problem does not hold up saving messages.
    return redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        retry=Retry(NoBackoff(), 0),
    )


def queue_due_jobs(db, queue, stream=STREAM, message_id=None, limit=500):
    """Queue jobs that are due, or just one message's job.

    A job that is still waiting 10 minutes later is queued again. The same ID
    can therefore be queued twice, so workers must check the job is still waiting.
    A job whose worker stopped before finishing goes back to waiting.
    Returns how many were queued. Raises redis.RedisError if the queue is down.
    """
    with db.transaction():
        rows = db.execute(
            """
            SELECT message_id FROM extraction_jobs
            WHERE status IN ('waiting', 'working') AND next_try_at <= now()
              AND (%(id)s::bigint IS NULL OR message_id = %(id)s)
            ORDER BY next_try_at LIMIT %(limit)s
            FOR UPDATE SKIP LOCKED
            """,
            {"id": message_id, "limit": limit},
        ).fetchall()
        ids = [row[0] for row in rows]
        for id in ids:
            queue.xadd(stream, {"message_id": id})
        db.execute(
            "UPDATE extraction_jobs SET status = 'waiting', next_try_at = now() + %s::interval"
            " WHERE message_id = ANY(%s)",
            [QUEUE_AGAIN_AFTER, ids],
        )
    return len(ids)
