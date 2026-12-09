-- Deck Picker feedback store (Cloudflare D1 / SQLite).
-- Raw feedback is append-only: rows are never deleted. A rater who re-rates the
-- same deck on the same UTC day gets a new row and the older rows are marked
-- superseded = 1, so the review job can collapse to the latest vote while
-- still seeing the history.

CREATE TABLE feedback (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at       TEXT    NOT NULL,              -- ISO-8601 UTC, server clock
  day              TEXT    NOT NULL,              -- YYYY-MM-DD (UTC), dedupe bucket
  deck_id          TEXT    NOT NULL,
  data_version     TEXT    NOT NULL,              -- decks.json version the tablet had
  client_version   TEXT    NOT NULL,              -- tablet semver
  rater_hash       TEXT    NOT NULL,              -- HMAC(HASH_SALT, steam id)
  ip_hash          TEXT    NOT NULL,              -- HMAC(HASH_SALT, IPv4 or IPv6 /64)
  payload_hash     TEXT    NOT NULL,              -- SHA-256 of the canonical rating, for exact-repeat dedupe
  power            TEXT    CHECK (power IN ('weaker', 'about_right', 'stronger')),
  salt             INTEGER CHECK (salt BETWEEN 1 AND 5),
  strategy         TEXT    CHECK (strategy IN ('yes', 'partly', 'no')),
  vibes_json       TEXT,                          -- {"chill": false, "fast": true}
  won              TEXT    CHECK (won IN ('yes', 'no', 'skip')),
  pod_size         INTEGER CHECK (pod_size BETWEEN 2 AND 8),
  experience       TEXT    CHECK (experience IN ('first_time', 'played_before')),
  other_brackets_json TEXT,                       -- [2, 3, 3]
  claimed_json     TEXT,                          -- tags the tablet showed: {"bracket":2,"salt":1,"strategies":[..],"vibes":[..]}
  note             TEXT    CHECK (note IS NULL OR length(note) <= 280),
  superseded       INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_feedback_rater_deck_day ON feedback (rater_hash, deck_id, day);
CREATE INDEX idx_feedback_ip_deck_day    ON feedback (ip_hash, deck_id, day);
CREATE INDEX idx_feedback_created        ON feedback (created_at);
CREATE INDEX idx_feedback_deck           ON feedback (deck_id);

-- One row per pseudonymous rater, for "burst of brand-new IDs" detection.
CREATE TABLE raters (
  rater_hash  TEXT    PRIMARY KEY,
  first_seen  TEXT    NOT NULL,
  last_seen   TEXT    NOT NULL,
  submissions INTEGER NOT NULL DEFAULT 0
);

-- Fixed-window counters. key = "<scope>:<hash>", window_start = unix seconds.
-- Pruned by the scheduled handler.
CREATE TABLE rate_limits (
  key          TEXT    NOT NULL,
  window_start INTEGER NOT NULL,
  count        INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (key, window_start)
) WITHOUT ROWID;
