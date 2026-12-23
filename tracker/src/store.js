/**
 * The D1 queries. The free plan allows 100,000 rows written a day, index entries
 * included, so each query keeps its writes few.
 */

// Caps per email, which also bound what reloading one pixel can write.
export const MIN_GAP_MS = 10 * 1000;
export const MAX_PER_DAY = 50;
const DAY_MS = 24 * 60 * 60 * 1000;
const DELETE_LIMIT = 5000;

// Failures before retries slow down, the step and the longest wait.
const FREE_ATTEMPTS = 3;
const BACKOFF_STEP_MS = 10 * 60 * 1000;
const BACKOFF_MAX_MS = 30 * 60 * 1000;

/** Store an open unless this email is over its caps. True if it was stored. */
export async function saveOpen(db, open) {
  const result = await db
    .prepare(
      `INSERT INTO events (tracking_id, opened_at, event_id, user_id, ip, user_agent)
       SELECT ?1, ?2, ?3, ?4, ?5, ?6
       WHERE NOT EXISTS (SELECT 1 FROM events WHERE tracking_id = ?1 AND opened_at > ?7)
         AND (SELECT count(*) FROM events WHERE tracking_id = ?1 AND opened_at > ?8) < ?9`,
    )
    .bind(
      open.tracking_id,
      open.opened_at,
      open.event_id,
      open.user_id,
      open.ip,
      open.user_agent,
      open.opened_at - MIN_GAP_MS,
      open.opened_at - DAY_MS,
      MAX_PER_DAY,
    )
    .run();
  return result.meta.changes > 0;
}

/** Waiting opens that may be tried now, the longest-waiting first. */
export async function dueOpens(db, now, limit) {
  const { results } = await db
    .prepare(
      `SELECT tracking_id, opened_at, event_id, user_id, ip, user_agent FROM events
       WHERE delivered_at IS NULL AND next_attempt_at <= ?1
       ORDER BY next_attempt_at, opened_at LIMIT ?2`,
    )
    .bind(now, limit)
    .all();
  return results;
}

// One bound parameter however many rows, found through the primary key.
const THESE_ROWS = `(tracking_id, opened_at, event_id) IN (
  SELECT value ->> 0, value ->> 1, value ->> 2 FROM json_each(?2))`;

const keysOf = (opens) =>
  JSON.stringify(opens.map((o) => [o.tracking_id, o.opened_at, o.event_id]));

export async function markDelivered(db, opens, now) {
  await db
    .prepare(`UPDATE events SET delivered_at = ?1 WHERE delivered_at IS NULL AND ${THESE_ROWS}`)
    .bind(now, keysOf(opens))
    .run();
}

/** Count a failure. After a few, wait longer each time, but never give up. */
export async function markFailed(db, opens, now) {
  await db
    .prepare(
      `UPDATE events SET
         attempts = attempts + 1,
         next_attempt_at = ?1 + max(0, min((attempts + 2 - ${FREE_ATTEMPTS}) * ${BACKOFF_STEP_MS}, ${BACKOFF_MAX_MS}))
       WHERE delivered_at IS NULL AND ${THESE_ROWS}`,
    )
    .bind(now, keysOf(opens))
    .run();
}

/** The app is answering again, so there is no reason to keep anything waiting. */
export async function endBackoff(db, now) {
  await db
    .prepare(
      "UPDATE events SET next_attempt_at = 0 WHERE delivered_at IS NULL AND next_attempt_at > ?1",
    )
    .bind(now)
    .run();
}

/** Only ever removes opens the app has confirmed. */
export async function deleteDelivered(db, before) {
  await db
    .prepare(
      `DELETE FROM events WHERE (tracking_id, opened_at, event_id) IN (
         SELECT tracking_id, opened_at, event_id FROM events
         WHERE delivered_at IS NOT NULL AND delivered_at < ?1 LIMIT ?2)`,
    )
    .bind(before, DELETE_LIMIT)
    .run();
}
