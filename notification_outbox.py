"""Durable per-channel delivery queue for monitor alerts."""

from contextlib import contextmanager
from uuid import uuid4

from market_assistant import journal

RETRY_DELAYS = (15, 60, 180, 600)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
LEASE_SECONDS = 120
DELIVERY_WINDOW = 3600


@contextmanager
def _queue():
    with journal() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS notification_outbox (
            alert_id TEXT NOT NULL, channel TEXT NOT NULL, destination TEXT NOT NULL,
            title TEXT NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt REAL NOT NULL, lease TEXT NOT NULL DEFAULT '', lease_until REAL NOT NULL DEFAULT 0,
            last_result TEXT NOT NULL DEFAULT '', PRIMARY KEY(alert_id, channel)
        )""")
        yield con


def enqueue(jobs):
    if jobs:
        with _queue() as con:
            con.executemany("""INSERT OR IGNORE INTO notification_outbox
                (alert_id, channel, destination, title, body, created_at, next_attempt)
                VALUES (:alert_id, :channel, :destination, :title, :body, :created_at, :created_at)""", jobs)


def claim(now, limit=2):
    """Lease due work so a second worker or a restart cannot claim it concurrently."""
    with _queue() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("""UPDATE notification_outbox SET status='failed', last_result='expired', lease=''
                       WHERE status IN ('pending','retrying','sending') AND lease_until <= ?
                         AND (created_at <= ? OR attempts >= ?)""", (now, now - DELIVERY_WINDOW, MAX_ATTEMPTS))
        con.execute("DELETE FROM notification_outbox WHERE created_at < ?", (now - 30 * 86400,))
        rows = con.execute("""SELECT alert_id, channel, destination, title, body, attempts
                            FROM notification_outbox WHERE status IN ('pending','retrying','sending')
                              AND next_attempt <= ? AND lease_until <= ?
                            ORDER BY next_attempt, created_at LIMIT ?""", (now, now, limit)).fetchall()
        jobs = []
        for alert_id, channel, destination, title, body, attempts in rows:
            lease = uuid4().hex
            con.execute("""UPDATE notification_outbox SET status='sending', attempts=attempts+1,
                           lease=?, lease_until=? WHERE alert_id=? AND channel=?""",
                        (lease, now + LEASE_SECONDS, alert_id, channel))
            jobs.append(dict(alert_id=alert_id, channel=channel, destination=destination, title=title,
                             body=body, attempts=attempts + 1, lease=lease))
    return jobs


def finish(job, result, now):
    """Store a delivery result, accepting updates only from the current lease."""
    if result in ("sent", "cancelled"):
        status, next_attempt = result, now
    elif job["attempts"] < MAX_ATTEMPTS:
        status, next_attempt = "retrying", now + RETRY_DELAYS[job["attempts"] - 1]
    else:
        status, next_attempt = "failed", now
    with _queue() as con:
        con.execute("""UPDATE notification_outbox SET status=?, next_attempt=?, last_result=?, lease='', lease_until=0
                       WHERE alert_id=? AND channel=? AND lease=?""",
                    (status, next_attempt, result, job["alert_id"], job["channel"], job["lease"]))


def states(alert_ids):
    if not alert_ids:
        return {}
    placeholders = ",".join("?" for _ in alert_ids)
    with _queue() as con:
        rows = con.execute(f"""SELECT alert_id, channel, status, attempts, next_attempt FROM notification_outbox
                             WHERE alert_id IN ({placeholders})""", tuple(alert_ids)).fetchall()
    result = {}
    for alert_id, channel, status, attempts, next_attempt in rows:
        result.setdefault(alert_id, {})[channel] = dict(status=status, attempts=attempts)
        if status == "retrying":
            result[alert_id][channel]["next_attempt"] = next_attempt
    return result
