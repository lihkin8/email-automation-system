-- One row per stored open. WITHOUT ROWID keeps the primary key from needing an
-- index of its own, since every index adds to D1's "rows written".
CREATE TABLE events (
  tracking_id     TEXT    NOT NULL,
  opened_at       INTEGER NOT NULL, -- Unix milliseconds, the Worker's clock
  event_id        TEXT    NOT NULL,
  user_id         INTEGER NOT NULL,
  ip              TEXT,
  user_agent      TEXT,
  delivered_at    INTEGER,          -- null until the app confirms it
  attempts        INTEGER NOT NULL DEFAULT 0,
  next_attempt_at INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (tracking_id, opened_at, event_id)
) WITHOUT ROWID;

CREATE INDEX events_pending ON events (next_attempt_at, opened_at) WHERE delivered_at IS NULL;
